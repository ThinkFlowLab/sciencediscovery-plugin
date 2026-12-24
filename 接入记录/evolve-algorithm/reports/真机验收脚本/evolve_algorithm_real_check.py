#!/usr/bin/env python3
"""Real host check for Evolve algorithm plugin (PLG-EVOLVE-ALG-01 + E2E-EVOLVE-01 flow)."""
import asyncio, json, os, pathlib, shutil, sys, uuid
sys.path.insert(0, '/home/administrator/workspace/agent/dev/sciencediscovery-plugin/e2e/plugin-verify')
from host_client import _connect
PKG = 'science.discovery.research'
OUT = pathlib.Path('/home/administrator/workspace/agent/dev/sciencediscovery-plugin-worktrees/evolve-algorithm/接入记录/evolve-algorithm/reports/真机证据-20261222')
WS_URL = os.environ.get('SD_WS', 'ws://127.0.0.1:19000/ws')
STATE_DIR = pathlib.Path(os.environ.get('SD_DATA_DIR', '/home/administrator/workspace/agent/dev/workswarm-trial/jw-data')) / 'extension/state/science.discovery.research/sessions'
MODEL = 'deepseek-v4.1-flash-1017'
BASE_WD = '/tmp/sd-verify/evolve-algorithm/workspace'

def walk(n):
    yield n
    for ch in (n.get('children') or []):
        yield from walk(ch)

def texts(frame):
    if not frame: return []
    return [x['props']['value'] for x in walk(frame['root'])
            if x.get('component') in ('Text', 'Button', 'Dropdown')
            and isinstance(x.get('props', {}).get('value'), str) and x['props']['value']]

def find_select(frame, aid):
    if not frame:
        return None
    for n in walk(frame['root']):
        for ev, d in (n.get('events') or {}).items():
            if ev == 'ui.select' and d.get('id') == aid:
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

async def make_session(c, name):
    tag = uuid.uuid4().hex[:6]
    wd = f'/tmp/sd-verify/evolve-algorithm/{name}-{tag}'
    shutil.copytree(BASE_WD, wd)
    p = await c.request('project.create', {'name': f'{name}-{tag}', 'project_dir': wd, 'work_mode': 'work'})
    pid = (p.get('payload') or {}).get('project_id')
    r = await c.request('session.create', {'mode': 'agent.work.normal', 'project_id': pid,
                                            'project_dir': wd, 'persist_session': True})
    sid = (r.get('payload') or {}).get('session_id')
    if not sid:
        raise RuntimeError(f'session create failed: {p} {r}')
    for slot, inst in [('conversation.input.below', ''), ('conversation.panel.right', 'notebook')]:
        await ready(c, sid, slot, inst)
    return sid, wd

async def send(c, sid, wd, msg, wait=25):
    params = {'session_id': sid, 'content': msg, 'query': msg, 'mode': 'agent.work.normal',
              'model_name': MODEL, 'cwd': wd, 'project_dir': wd, 'trusted_dirs': [wd],
              'supports_user_interaction': False, 'agent_ref': {'mode': 'agent.work.normal', 'id': 'default'}}
    start = len(c.events)
    r = await c.request('chat.send', params, timeout=30, is_stream=True)
    got_final = False
    for _ in range(wait * 2):
        await c.pump(0.5)
        finals = [e for e in c.events[start:] if e.get('type') == 'event'
                  and e.get('event') in ('chat.final', 'chat.error')]
        if finals:
            got_final = True
            break
    # Wait for the turn to settle before the next user message.
    await asyncio.sleep(3.0 if got_final else 3.0)
    await c.pump(1.0)
    out = []
    for e in c.events[start:]:
        if e.get('type') == 'event' and e.get('event') in ('chat.final', 'chat.error'):
            p = e.get('payload') or {}
            t = p.get('content') or p.get('text') or p.get('message') or ''
            if t: out.append(str(t))
    return r.get('ok'), out

async def main():
    ev = {}
    c = await _connect(WS_URL)
    try:
        q = await c.request('extensions.v2.query', {})
        ev['version_query'] = [(p['package_id'], p['active_version'], p['status']) for p in q['payload']['state']['packages']]
        # 1. panel registry info + bar algorithm menu
        sid1, wd1 = await make_session(c, 'sd-verify-evolve-alg-panel')
        ev['panel_session'] = sid1
        await send(c, sid1, wd1, '/evolve-design', wait=15)
        await ready(c, sid1, 'conversation.panel.right', 'notebook')
        await ready(c, sid1, 'conversation.input.below', '')
        panel_texts = texts(c.frames.get(('conversation.panel.right', 'notebook', PKG)))
        ev['panel_info_texts'] = [t for t in panel_texts
            if t in ('PUCT', 'OpenEvolve', '已注册算法', '2 个')
            or 'PUCT 树搜索' in t or 'OpenEvolve 岛屿' in t or '单次上限' in t or '--algorithm' in t]
        bar = c.frames.get(('conversation.input.below', 'mode', PKG))
        ev['bar_texts'] = texts(bar)[:30]
        ev['algorithm_menu_present'] = find_select(bar, 'ed_algorithm') is not None
        if ev['algorithm_menu_present']:
            await c.request('webui.dispatch', {'session_id': sid1, 'event': 'ui.select',
                'target': {'session_id': sid1, 'slot_id': 'conversation.input.below', 'package_id': PKG, 'instance_key': 'mode'},
                'payload': {'action_id': 'ed_algorithm', 'args': {}, 'data': {'key': 'openevolve'},
                            'node_key': '0', 'revision': bar.get('revision')}})
            await asyncio.sleep(1.2); await c.pump(0.6)
        ev['state_after_menu'] = {k: v for k, v in state_of(sid1).items() if k in ('algorithm', 'mode', 'page')}

        # 2. unknown algorithm rejection
        sid2, wd2 = await make_session(c, 'sd-verify-evolve-alg-unknown')
        ok, out = await send(c, sid2, wd2, '/evolve-design --algorithm nope experiment.json', wait=20)
        await ready(c, sid2)
        d2 = state_of(sid2).get('design') or {}
        ev['unknown'] = {'send_ok': ok, 'chat': out,
            'design': {k: d2.get(k) for k in ('algorithm', 'status', 'step', 'error', 'auto')},
            'panel_tail': texts(c.frames.get(('conversation.panel.right', 'notebook', PKG)))[-8:]}

        # 3. real flow: OpenEvolve chosen by command, confirmations to completion
        sid3, wd3 = await make_session(c, 'sd-verify-evolve-alg-flow')
        ev['flow_session'] = sid3
        flow = []
        for msg, wait in [('/evolve-design --algorithm openevolve experiment.json', 20),
                          ('确认检查点 1', 35), ('确认检查点 2', 30), ('确认检查点 3', 45)]:
            ok, out = await send(c, sid3, wd3, msg, wait=wait)
            d = state_of(sid3).get('design') or {}
            flow.append({'msg': msg, 'send_ok': ok, 'chat': [t[:600] for t in out],
                         'design': {k: d.get(k) for k in ('algorithm', 'status', 'step', 'error', 'rounds', 'workers')},
                         'job_method': (d.get('job') or {}).get('method') if isinstance(d.get('job'), dict) else None})
        ev['flow'] = flow
        final = state_of(sid3).get('design') or {}
        job = final.get('job') if isinstance(final.get('job'), dict) else {}
        ev['flow_final_job'] = {k: job.get(k) for k in ('method', 'status', 'winner', 'evaluated') }
        await ready(c, sid3)
        ev['flow_final_panel'] = texts(c.frames.get(('conversation.panel.right', 'notebook', PKG)))[:80]
    finally:
        await c.ws.close()
    (OUT / 'evolve_algorithm_real.json').write_text(json.dumps(ev, ensure_ascii=False, indent=2), encoding='utf-8')
    print('saved', OUT / 'evolve_algorithm_real.json')

asyncio.run(main())
