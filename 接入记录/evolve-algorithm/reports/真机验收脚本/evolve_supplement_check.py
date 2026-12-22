#!/usr/bin/env python3
"""Supplement E2E-EVOLVE-01/02: branch edit feedback, replay diff panel, stop retaining scored candidate."""
import asyncio, json, os, pathlib, shutil, sys, uuid
sys.path.insert(0, '/home/administrator/workspace/agent/dev/sciencediscovery-plugin/e2e/plugin-verify')
from host_client import _connect
PKG = 'science.discovery.research'
OUT = pathlib.Path('/home/administrator/workspace/agent/dev/sciencediscovery-plugin-worktrees/evolve-algorithm/接入记录/evolve-algorithm/reports/真机证据-20261222')
WS = os.environ.get('SD_WS', 'ws://127.0.0.1:19000/ws')
STATE_DIR = pathlib.Path(os.environ.get('SD_DATA_DIR', '/home/administrator/workspace/agent/dev/workswarm-trial/jw-data')) / 'extension/state/science.discovery.research/sessions'
MODEL = 'deepseek-v4.1-flash-1017'
BASE = '/tmp/sd-verify/evolve-algorithm/workspace'
STOP = '/tmp/sd-verify/evolve-stop2/workspace'

def walk(n):
    yield n
    for ch in (n.get('children') or []):
        yield from walk(ch)

def texts(frame):
    if not frame: return []
    return [x['props']['value'] for x in walk(frame['root'])
            if x.get('component') in ('Text', 'Button', 'Dropdown')
            and isinstance(x.get('props', {}).get('value'), str) and x['props']['value']]

def find_action(frame, aid):
    if not frame: return None
    for n in walk(frame['root']):
        for ev, d in (n.get('events') or {}).items():
            if ev == 'ui.click' and d.get('id') == aid:
                return n
    return None

def state_of(sid):
    p = STATE_DIR / f'{sid}.json'
    if not p.is_file(): return {}
    data = json.loads(p.read_text(encoding='utf-8'))
    r = data.get('research') or {}
    return r.get('value') or r or {}

async def ready(c, sid, slot='conversation.panel.right', inst='notebook'):
    await c.request('webui.dispatch', {'session_id': sid, 'event': 'ui.ready',
        'target': {'session_id': sid, 'slot_id': slot, 'package_id': PKG, 'instance_key': inst}, 'payload': {}})
    await asyncio.sleep(0.8); await c.pump(0.5)

async def make_session(c, name, src):
    tag = uuid.uuid4().hex[:6]
    wd = f'/tmp/sd-verify/evolve-algorithm/{name}-{tag}'
    shutil.copytree(src, wd)
    p = await c.request('project.create', {'name': f'{name}-{tag}', 'project_dir': wd, 'work_mode': 'work'})
    pid = (p.get('payload') or {}).get('project_id')
    r = await c.request('session.create', {'mode': 'agent.work.normal', 'project_id': pid, 'project_dir': wd, 'persist_session': True})
    sid = (r.get('payload') or {}).get('session_id')
    if not sid: raise RuntimeError(f'session failed: {p} {r}')
    await ready(c, sid)
    return sid, wd

async def send(c, sid, wd, msg, wait=40):
    params = {'session_id': sid, 'content': msg, 'query': msg, 'mode': 'agent.work.normal',
              'model_name': MODEL, 'cwd': wd, 'project_dir': wd, 'trusted_dirs': [wd],
              'supports_user_interaction': False, 'agent_ref': {'mode': 'agent.work.normal', 'id': 'default'}}
    start = len(c.events)
    r = await c.request('chat.send', params, timeout=30, is_stream=True)
    for _ in range(wait * 2):
        await c.pump(0.5)
        if [e for e in c.events[start:] if e.get('type') == 'event' and e.get('event') in ('chat.final', 'chat.error')]:
            break
    await asyncio.sleep(2.5); await c.pump(1.0)
    out = []
    for e in c.events[start:]:
        if e.get('type') == 'event' and e.get('event') in ('chat.final', 'chat.error'):
            p = e.get('payload') or {}
            t = p.get('content') or p.get('text') or ''
            if t: out.append(str(t))
    return r.get('ok'), out

async def main():
    ev = {}
    c = await _connect(WS)
    try:
        q = await c.request('extensions.v2.query', {})
        ev['version_query'] = [(p['package_id'], p['active_version'], p['status']) for p in q['payload']['state']['packages']]
        # E2E-EVOLVE-01: modify branch at checkpoint 1 then complete; open replay reader
        sid, wd = await make_session(c, 'sd-verify-evolve-supp-flow', BASE)
        ok, out = await send(c, sid, wd, '/evolve-design --algorithm openevolve experiment.json', wait=20)
        d0 = state_of(sid).get('design') or {}
        ok1, out1 = await send(c, sid, wd, '改为 2 次扩展', wait=20)
        d1 = state_of(sid).get('design') or {}
        ev['branch_edit'] = {'before_rounds': d0.get('rounds'), 'chat': out1[:1],
                             'after_rounds': d1.get('rounds'), 'status': d1.get('status'), 'step': d1.get('step')}
        flow = []
        for msg, wait in [('确认检查点 1', 35), ('确认检查点 2', 30), ('确认检查点 3', 70)]:
            okk, outt = await send(c, sid, wd, msg, wait=wait)
            dd = state_of(sid).get('design') or {}
            flow.append({'msg': msg, 'chat': outt[:1], 'status': dd.get('status'), 'step': dd.get('step'),
                         'rounds': dd.get('rounds')})
        ev['flow'] = flow
        final = state_of(sid).get('design') or {}
        job = final.get('job') if isinstance(final.get('job'), dict) else {}
        ev['flow_final'] = {'status': final.get('status'), 'rounds': final.get('rounds'),
                            'job_method': job.get('method'), 'winner': job.get('winner'),
                            'evaluated': job.get('evaluated')}
        await ready(c, sid)
        panel = c.frames.get(('conversation.panel.right', 'notebook', PKG))
        ev['flow_panel_tail'] = texts(panel)[-25:]
        node = find_action(panel, 'ed_replay')
        ev['replay_action_present'] = node is not None
        if node:
            await c.request('webui.dispatch', {'session_id': sid, 'event': 'ui.click',
                'target': {'session_id': sid, 'slot_id': 'conversation.panel.right', 'package_id': PKG, 'instance_key': 'notebook'},
                'payload': {'action_id': 'ed_replay', 'args': {}, 'data': {}, 'node_key': '0', 'revision': panel.get('revision')}})
            await asyncio.sleep(1.5); await c.pump(0.6)
            await ready(c, sid, 'conversation.panel.right', 'reader')
            rr = c.frames.get(('conversation.panel.right', 'reader', PKG))
            ev['reader_after_replay'] = {'present': rr is not None,
                'root_component': ((rr or {}).get('root') or {}).get('component'),
                'target': (rr or {}).get('target'),
                'texts': texts(rr)[:20]}
        # E2E-EVOLVE-02: stop only after a candidate is scored
        sid2, wd2 = await make_session(c, 'sd-verify-evolve-supp-stop', STOP)
        for msg, wait in [('/evolve-design --algorithm openevolve experiment.json', 20), ('确认检查点 1', 35), ('确认检查点 2', 30)]:
            await send(c, sid2, wd2, msg, wait=wait)
        params = {'session_id': sid2, 'content': '确认检查点 3', 'query': '确认检查点 3', 'mode': 'agent.work.normal',
                  'model_name': MODEL, 'cwd': wd2, 'project_dir': wd2, 'trusted_dirs': [wd2],
                  'supports_user_interaction': False, 'agent_ref': {'mode': 'agent.work.normal', 'id': 'default'}}
        await c.request('chat.send', params, timeout=30, is_stream=True)
        observed = None
        for i in range(50):
            await c.pump(0.5)
            f = c.frames.get(('conversation.panel.right', 'notebook', PKG))
            ptxt = ' | '.join(texts(f))
            d = state_of(sid2).get('design') or {}
            if any(s in ptxt for s in ('新候选 1', '候选 1', '已评估 1', '已计分 1')):
                observed = {'panel': ptxt[:400], 'progress_len': len(d.get('progress') or []), 'iter': i}
                break
            if d.get('status') in ('done', 'cancelled', 'failed'):
                observed = {'status_before_stop': d.get('status'), 'panel': ptxt[:400], 'iter': i}
                break
        await ready(c, sid2)
        f2 = c.frames.get(('conversation.panel.right', 'notebook', PKG))
        pre_panel = ' | '.join(texts(f2))
        stop_params = dict(params); stop_params['content'] = '停止实验'; stop_params['query'] = '停止实验'
        await c.request('chat.send', stop_params, timeout=30, is_stream=True)
        for _ in range(15):
            await c.pump(1.0)
        await ready(c, sid2)
        d2 = state_of(sid2).get('design') or {}
        post_panel = texts(c.frames.get(('conversation.panel.right', 'notebook', PKG)))
        ev['stop'] = {'observation': observed, 'pre_stop_panel_excerpt': pre_panel[:600],
                      'status': d2.get('status'), 'step': d2.get('step'),
                      'post_panel': post_panel[-25:]}
    finally:
        await c.ws.close()
    (OUT / 'evolve_supplement_real.json').write_text(json.dumps(ev, ensure_ascii=False, indent=2), encoding='utf-8')
    print('saved', OUT / 'evolve_supplement_real.json')

asyncio.run(main())
