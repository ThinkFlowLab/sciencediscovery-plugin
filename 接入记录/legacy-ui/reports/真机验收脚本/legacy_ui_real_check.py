#!/usr/bin/env python3
"""Real host check for UI slots, multi-session rendering and reader target."""
import asyncio, json, os, pathlib, shutil, sys, uuid
sys.path.insert(0, '/home/administrator/workspace/agent/dev/sciencediscovery-plugin/e2e/plugin-verify')
from host_client import _connect
PKG = 'science.discovery.research'
OUT = pathlib.Path('/home/administrator/workspace/agent/dev/sciencediscovery-plugin-worktrees/legacy-ui/接入记录/legacy-ui/reports/真机证据-20261222')
WS_URL = os.environ.get('SD_WS', 'ws://127.0.0.1:19000/ws')
DATA_DIR = pathlib.Path(os.environ.get('SD_DATA_DIR', '/home/administrator/workspace/agent/dev/workswarm-trial/jw-data'))
STATE_DIR = DATA_DIR / 'extension/state/science.discovery.research/sessions'
BASE_WD = '/tmp/sd-verify/legacy-ui/workspace'
pathlib.Path(BASE_WD).mkdir(parents=True, exist_ok=True)
MODEL = 'deepseek-v4.1-flash-1017'

def walk(n):
    yield n
    for ch in (n.get('children') or []):
        yield from walk(ch)

def texts(frame):
    if not frame: return []
    return [x['props']['value'] for x in walk(frame['root'])
            if x.get('component') in ('Text', 'Button', 'Dropdown')
            and isinstance(x.get('props', {}).get('value'), str) and x['props']['value']]

async def ready(c, sid, slot, inst=''):
    await c.request('webui.dispatch', {'session_id': sid, 'event': 'ui.ready',
        'target': {'session_id': sid, 'slot_id': slot, 'package_id': PKG, 'instance_key': inst}, 'payload': {}})
    await asyncio.sleep(0.9); await c.pump(0.5)

async def make_session(c, name):
    tag = uuid.uuid4().hex[:6]
    wd = f'/tmp/sd-verify/legacy-ui/{name}-{tag}'
    pathlib.Path(wd).mkdir(parents=True, exist_ok=True)
    p = await c.request('project.create', {'name': f'{name}-{tag}', 'project_dir': wd, 'work_mode': 'work'})
    pid = (p.get('payload') or {}).get('project_id')
    r = await c.request('session.create', {'mode': 'agent.work.normal', 'project_id': pid,
                                            'project_dir': wd, 'persist_session': True})
    sid = (r.get('payload') or {}).get('session_id')
    if not sid: raise RuntimeError(f'session create failed: {p} {r}')
    for slot, inst in [('conversation.input.below', ''), ('conversation.panel.right', 'notebook')]:
        await ready(c, sid, slot, inst)
    return sid, wd

def renders_for(c, sid):
    out = []
    for e in c.events:
        if e.get('type') == 'event' and e.get('event') == 'webui.render':
            t = (e.get('payload') or {}).get('target') or {}
            if t.get('session_id') == sid:
                out.append(e.get('payload'))
    return out

async def send(c, sid, wd, msg, wait=20):
    params = {'session_id': sid, 'content': msg, 'query': msg, 'mode': 'agent.work.normal',
              'model_name': MODEL, 'cwd': wd, 'project_dir': wd, 'trusted_dirs': [wd],
              'supports_user_interaction': False, 'agent_ref': {'mode': 'agent.work.normal', 'id': 'default'}}
    r = await c.request('chat.send', params, timeout=30, is_stream=True)
    for _ in range(wait * 2):
        await c.pump(0.5)
        if [e for e in c.events if e.get('type') == 'event' and e.get('event') in ('chat.final', 'chat.error')]:
            break
    await asyncio.sleep(1.0); await c.pump(0.5)
    return r.get('ok')

def state_of(sid):
    p = STATE_DIR / f'{sid}.json'
    if not p.is_file(): return {}
    data = json.loads(p.read_text(encoding='utf-8'))
    r = data.get('research') or {}
    return r.get('value') or r or {}

async def main():
    ev = {}
    c = await _connect(WS_URL)
    try:
        q = await c.request('extensions.v2.query', {})
        ev['version_query'] = [(p['package_id'], p['active_version'], p['status']) for p in q['payload']['state']['packages']]
        sid_a, wd_a = await make_session(c, 'sd-verify-legacy-ui-a')
        sid_b, wd_b = await make_session(c, 'sd-verify-legacy-ui-b')
        ev['sessions'] = {'a': sid_a, 'b': sid_b}
        await ready(c, sid_a, 'conversation.session.content.after', '')
        await ready(c, sid_a, 'conversation.input.below', '')
        ev['slot_contributions'] = {
            'mode': any((p.get('target') or {}).get('slot_id') == 'conversation.input.below' and (p.get('target') or {}).get('session_id') == sid_a for p in renders_for(c, sid_a)),
            'notebook': any((p.get('target') or {}).get('instance_key') == 'notebook' for p in renders_for(c, sid_a)),
        }
        # mode switch in A only; B must stay off
        await send(c, sid_a, wd_a, '/evolve-design', wait=10)
        await ready(c, sid_a, 'conversation.panel.right', 'notebook')
        await ready(c, sid_b, 'conversation.panel.right', 'notebook')
        ev['state_a'] = {k: state_of(sid_a).get(k) for k in ('mode', 'page')}
        ev['state_b'] = {k: state_of(sid_b).get(k) for k in ('mode', 'page')}
        ra = [p for p in renders_for(c, sid_a) if (p.get('target') or {}).get('instance_key') == 'notebook'][-1]
        rb = [p for p in renders_for(c, sid_b) if (p.get('target') or {}).get('instance_key') == 'notebook'][-1]
        ev['panel_a_titles'] = texts(ra)[:12]
        ev['panel_b_titles'] = texts(rb)[:12]
        ev['sessions_isolated'] = (ra.get('target', {}).get('session_id') != rb.get('target', {}).get('session_id')
                                   and 'Evolve' in texts(ra) and 'Evolve' in texts(rb))
        # reader instance contribution
        await ready(c, sid_a, 'conversation.panel.right', 'reader')
        rr = [p for p in renders_for(c, sid_a) if (p.get('target') or {}).get('instance_key') == 'reader']
        ev['reader_render'] = {'present': bool(rr),
            'root_component': ((rr[-1].get('root') or {}).get('component') if rr else None),
            'target': (rr[-1].get('target') if rr else None)}
        # reconnect and render again: frames still served per session
        await c.ws.close()
        c = await _connect(WS_URL)
        await ready(c, sid_a, 'conversation.panel.right', 'notebook')
        await ready(c, sid_b, 'conversation.panel.right', 'notebook')
        ra2 = [p for p in renders_for(c, sid_a) if (p.get('target') or {}).get('instance_key') == 'notebook']
        rb2 = [p for p in renders_for(c, sid_b) if (p.get('target') or {}).get('instance_key') == 'notebook']
        ev['after_reconnect'] = {'a': bool(ra2), 'b': bool(rb2),
            'a_titles_tail': texts(ra2[-1])[:10] if ra2 else [], 'b_titles_tail': texts(rb2[-1])[:10] if rb2 else []}
    finally:
        await c.ws.close()
    (OUT / 'legacy_ui_real.json').write_text(json.dumps(ev, ensure_ascii=False, indent=2), encoding='utf-8')
    print('saved', OUT / 'legacy_ui_real.json')

asyncio.run(main())
