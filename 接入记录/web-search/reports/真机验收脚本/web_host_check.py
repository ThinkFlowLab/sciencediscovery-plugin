#!/usr/bin/env python3
"""Host-side web search / proxy checks for E2E-WEB-01 and E2E-PROXY-01."""
import asyncio, json, os, sys
from pathlib import Path
sys.path.insert(0, '/home/administrator/workspace/agent/dev/sciencediscovery-plugin/e2e/plugin-verify')
from host_client import _connect

OUT = Path('/home/administrator/workspace/agent/dev/sciencediscovery-plugin-worktrees/web-search/接入记录/web-search/reports/真机证据-20261222')
OUT.mkdir(parents=True, exist_ok=True)
KEY_FIELDS = ('jina_api_key', 'bocha_api_key', 'perplexity_api_key', 'serper_api_key',
              'api_key', 'vision_api_key', 'audio_api_key', 'video_api_key')

def summarize_config(payload):
    out = {'freeSearch': {}, 'keys': {}, 'proxyFields': [], 'searchFields': []}
    for k in ('free_search_ddg_enabled', 'free_search_bing_enabled', 'free_search_proxy_url'):
        out['freeSearch'][k] = payload.get(k)
    for k in KEY_FIELDS:
        v = payload.get(k)
        out['keys'][k] = {
            'present': bool(v),
            'masked': isinstance(v, str) and any(c in v for c in '*…•●'),
            'length': len(v) if isinstance(v, str) else None,
        }
    out['proxyFields'] = [k for k in payload if 'proxy' in k.lower()]
    out['searchFields'] = [k for k in payload if 'search' in k.lower()]
    return out

async def main():
    ev = {}
    c = await _connect(os.environ.get('SD_WS', 'ws://127.0.0.1:19000/ws'))
    try:
        q = await c.request('extensions.v2.query', {})
        ev['version_query'] = [(p['package_id'], p['active_version'], p['status'])
                               for p in q['payload']['state']['packages']]
        g0 = await c.request('config.get', {})
        p0 = g0.get('payload') or {}
        ev['config_before'] = summarize_config(p0)
        original = p0.get('free_search_ddg_enabled', 'false')
        target = 'false' if str(original).lower() in ('true', '1', 'yes', 'on') else 'true'
        s1 = await c.request('config.set', {'free_search_ddg_enabled': target})
        g1 = await c.request('config.get', {})
        ev['toggle_on'] = {'ok': s1.get('ok'), 'payload': s1.get('payload'),
                           'value_after': (g1.get('payload') or {}).get('free_search_ddg_enabled')}
        s2 = await c.request('config.set', {'free_search_ddg_enabled': original})
        g2 = await c.request('config.get', {})
        ev['toggle_restore'] = {'ok': s2.get('ok'), 'payload': s2.get('payload'),
                                'value_after': (g2.get('payload') or {}).get('free_search_ddg_enabled'),
                                'expected': original}
        bad = await c.request('config.set', {'free_search_unknown_field_xyz': 'true'})
        ev['unknown_key'] = {'ok': bad.get('ok'), 'error': bad.get('error'), 'code': bad.get('code')}
    finally:
        await c.ws.close()
    (OUT / 'web_config_real.json').write_text(json.dumps(ev, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(ev, ensure_ascii=False, indent=2)[:3000])

asyncio.run(main())
