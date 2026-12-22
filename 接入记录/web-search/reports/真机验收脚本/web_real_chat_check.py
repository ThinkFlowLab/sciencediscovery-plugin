#!/usr/bin/env python3
"""Real host chat check: host web tools allowed by plugin prompt/tool.check."""
import asyncio, json, os, pathlib, sys, uuid
sys.path.insert(0, '/home/administrator/workspace/agent/dev/sciencediscovery-plugin/e2e/plugin-verify')
from host_client import _connect
PKG = 'science.discovery.research'
OUT = pathlib.Path('/home/administrator/workspace/agent/dev/sciencediscovery-plugin-worktrees/web-search/接入记录/web-search/reports/真机证据-20261222')
WS = os.environ.get('SD_WS', 'ws://127.0.0.1:19000/ws')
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

async def ready(c, sid):
    await c.request('webui.dispatch', {'session_id': sid, 'event': 'ui.ready',
        'target': {'session_id': sid, 'slot_id': 'conversation.panel.right', 'package_id': PKG, 'instance_key': 'notebook'}, 'payload': {}})
    await asyncio.sleep(0.8); await c.pump(0.4)

async def make_session(c, name, wd):
    shutil_ok = True
    pathlib.Path(wd).mkdir(parents=True, exist_ok=True)
    tag = uuid.uuid4().hex[:6]
    p = await c.request('project.create', {'name': f'{name}-{tag}', 'project_dir': wd, 'work_mode': 'work'})
    pid = (p.get('payload') or {}).get('project_id')
    r = await c.request('session.create', {'mode': 'agent.work.normal', 'project_id': pid,
                                            'project_dir': wd, 'persist_session': True})
    sid = (r.get('payload') or {}).get('session_id')
    if not sid: raise RuntimeError(f'session: {p} {r}')
    await ready(c, sid)
    return sid

async def send(c, sid, wd, msg, wait=60):
    params = {'session_id': sid, 'content': msg, 'query': msg, 'mode': 'agent.work.normal',
              'model_name': MODEL, 'cwd': wd, 'project_dir': wd, 'trusted_dirs': [wd],
              'supports_user_interaction': False, 'agent_ref': {'mode': 'agent.work.normal', 'id': 'default'}}
    start = len(c.events)
    r = await c.request('chat.send', params, timeout=30, is_stream=True)
    for _ in range(wait * 2):
        await c.pump(0.5)
        if [e for e in c.events[start:] if e.get('type') == 'event' and e.get('event') in ('chat.final', 'chat.error')]:
            break
    await asyncio.sleep(2.0); await c.pump(0.5)
    events = [e for e in c.events[start:] if e.get('type') == 'event']
    names = sorted({e.get('event') for e in events})
    finals = []
    tool_events = []
    for e in events:
        p = e.get('payload') or {}
        t = p.get('content') or p.get('text') or p.get('message') or ''
        if e.get('event') in ('chat.final', 'chat.error') and t:
            finals.append(str(t))
        s = json.dumps(p, ensure_ascii=False)
        if any(k in s for k in ('free_search', 'mcp_free_search', 'fetch_webpage', 'mcp_fetch_webpage', 'web_search', 'web_fetch')):
            tool_events.append({'event': e.get('event'), 'snippet': s[:600]})
    return r.get('ok'), finals, names, tool_events

async def main():
    ev = {}
    c = await _connect(WS)
    try:
        q = await c.request('extensions.v2.query', {})
        ev['version_query'] = [(p['package_id'], p['active_version'], p['status']) for p in q['payload']['state']['packages']]
        g = await c.request('config.get', {})
        p0 = g.get('payload') or {}
        ev['config_before'] = {k: p0.get(k) for k in ('free_search_ddg_enabled', 'free_search_bing_enabled', 'free_search_proxy_url')}
        original = p0.get('free_search_ddg_enabled', 'false')
        # enable free search and run a real model turn requesting web search
        s1 = await c.request('config.set', {'free_search_ddg_enabled': 'true', 'free_search_bing_enabled': 'true'})
        g1 = await c.request('config.get', {})
        ev['enabled'] = {'ok': s1.get('ok'), 'updated': (s1.get('payload') or {}).get('updated'),
                         'ddg': (g1.get('payload') or {}).get('free_search_ddg_enabled'),
                         'bing': (g1.get('payload') or {}).get('free_search_bing_enabled')}
        wd = '/tmp/sd-verify/web-search/workspace'
        sid = await make_session(c, 'sd-verify-web-search', wd)
        ok, finals, names, tool_events = await send(c, sid, wd,
            '请联网搜索 Python 官方网站，并给出官网首页链接。', wait=60)
        await ready(c, sid)
        ev['search_enabled_turn'] = {'send_ok': ok, 'chat': [t[:1200] for t in finals], 'event_names': names,
            'tool_events': tool_events[:20], 'panel_tail': texts(c.frames.get(('conversation.panel.right', 'notebook', PKG)))[-12:]}
        # restore both switches to original false
        await c.request('config.set', {'free_search_ddg_enabled': original, 'free_search_bing_enabled': 'false'})
        g2 = await c.request('config.get', {})
        ev['restored'] = {k: (g2.get('payload') or {}).get(k) for k in ('free_search_ddg_enabled', 'free_search_bing_enabled')}
        # all switches off: ask to search, verify no tool available / no fabricated claim
        sid2 = await make_session(c, 'sd-verify-web-search-off', wd + '-off')
        ok2, finals2, names2, tool_events2 = await send(c, sid2, wd + '-off',
            '请联网搜索今天的新闻并给出一个链接。', wait=60)
        await ready(c, sid2)
        ev['search_disabled_turn'] = {'send_ok': ok2, 'chat': [t[:1200] for t in finals2], 'event_names': names2,
            'tool_events': tool_events2[:10], 'panel_tail': texts(c.frames.get(('conversation.panel.right', 'notebook', PKG)))[-10:]}
    finally:
        await c.ws.close()
    (OUT / 'web_real_chat.json').write_text(json.dumps(ev, ensure_ascii=False, indent=2), encoding='utf-8')
    print('saved', OUT / 'web_real_chat.json')

asyncio.run(main())
