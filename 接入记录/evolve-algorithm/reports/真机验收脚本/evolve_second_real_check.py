#!/usr/bin/env python3
"""Real host check for E2E-EVOLVE-02: failure card retry and stop with candidates kept."""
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

def state_of(sid):
    p = STATE_DIR / f'{sid}.json'
    if not p.is_file(): return {}
    data = json.loads(p.read_text(encoding='utf-8'))
    r = data.get('research') or {}
    return r.get('value') or r or {}

async def ready(c, sid):
    await c.request('webui.dispatch', {'session_id': sid, 'event': 'ui.ready',
        'target': {'session_id': sid, 'slot_id': 'conversation.panel.right', 'package_id': PKG, 'instance_key': 'notebook'}, 'payload': {}})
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
    await asyncio.sleep(2.0); await c.pump(1.0)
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
        # failure card then fix and retry
        sid, wd = await make_session(c, 'sd-verify-evolve-fail', BASE)
        pathlib.Path(wd, 'evaluate.py').write_text("raise RuntimeError('evaluator broken')\n")
        fail = []
        ok, out = await send(c, sid, wd, '/evolve-design --algorithm openevolve experiment.json', wait=20)
        ok1, out1 = await send(c, sid, wd, '确认检查点 1', wait=35)
        await ready(c, sid)
        d = state_of(sid).get('design') or {}
        fail.append({'after': 'confirm1', 'chat': out1[:1], 'status': d.get('status'), 'error': d.get('error'),
                     'panel_tail': texts(c.frames.get(('conversation.panel.right', 'notebook', PKG)))[-8:]})
        # fix evaluator and retry
        shutil.copy(pathlib.Path(BASE, 'evaluate.py'), pathlib.Path(wd, 'evaluate.py'))
        ok2, out2 = await send(c, sid, wd, '重试', wait=25)
        await ready(c, sid)
        d = state_of(sid).get('design') or {}
        fail.append({'after': 'retry', 'chat': out2[:1], 'status': d.get('status'), 'error': d.get('error')})
        for msg, wait in [('确认检查点 1', 35), ('确认检查点 2', 30), ('确认检查点 3', 45)]:
            ok3, out3 = await send(c, sid, wd, msg, wait=wait)
            d = state_of(sid).get('design') or {}
            fail.append({'after': msg, 'chat': out3[:1], 'status': d.get('status'), 'step': d.get('step')})
        ev['failure_retry'] = fail
        # stop without pause: slow candidate, 4 expansions, send stop right after confirm3
        sid2, wd2 = await make_session(c, 'sd-verify-evolve-stop', STOP)
        for msg, wait in [('/evolve-design --algorithm openevolve experiment.json', 20), ('确认检查点 1', 35), ('确认检查点 2', 30)]:
            await send(c, sid2, wd2, msg, wait=wait)
        params = {'session_id': sid2, 'content': '确认检查点 3', 'query': '确认检查点 3', 'mode': 'agent.work.normal',
                  'model_name': MODEL, 'cwd': wd2, 'project_dir': wd2, 'trusted_dirs': [wd2],
                  'supports_user_interaction': False, 'agent_ref': {'mode': 'agent.work.normal', 'id': 'default'}}
        await c.request('chat.send', params, timeout=30, is_stream=True)
        observed = ''
        for _ in range(40):
            await c.pump(0.5)
            d_probe = state_of(sid2).get('design') or {}
            if d_probe.get('progress'):
                observed = 'state_progress'
                break
            await ready(c, sid2)
            ptxt = ' | '.join(texts(c.frames.get(('conversation.panel.right', 'notebook', PKG))))
            if '新候选 1' in ptxt or '候选 1' in ptxt or '已评估 1' in ptxt:
                observed = ptxt[:200]
                break
        await asyncio.sleep(0.8)
        stop_params = dict(params); stop_params['content'] = '停止实验'; stop_params['query'] = '停止实验'
        await c.request('chat.send', stop_params, timeout=30, is_stream=True)
        for _ in range(20):
            await c.pump(1.0)
        await ready(c, sid2)
        d2 = state_of(sid2).get('design') or {}
        ev['stop'] = {'observed': observed, 'status': d2.get('status'), 'step': d2.get('step'),
                      'panel_tail': texts(c.frames.get(('conversation.panel.right', 'notebook', PKG)))[-20:]}
    finally:
        await c.ws.close()
    (OUT / 'evolve_second_real.json').write_text(json.dumps(ev, ensure_ascii=False, indent=2), encoding='utf-8')
    print('saved', OUT / 'evolve_second_real.json')

asyncio.run(main())
