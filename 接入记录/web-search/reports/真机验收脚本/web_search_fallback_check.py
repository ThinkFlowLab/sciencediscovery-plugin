#!/usr/bin/env python3
"""Host 0.2.11.beta1 free-search fallback/error contract check (no network)."""
import json, os
from pathlib import Path
from jiuwenswarm.agents.harness.common.tools import search_tools as st
OUT = Path('/home/administrator/workspace/agent/dev/sciencediscovery-plugin-worktrees/web-search/接入记录/web-search/reports/真机证据-20261222/search_fallback_check.json')
res = {}
old = {k: os.environ.get(k) for k in ('FREE_SEARCH_DDG_ENABLED', 'FREE_SEARCH_BING_ENABLED')}
orig_ddg, orig_jina, orig_bing = st._search_duckduckgo_sync, st._search_duckduckgo_via_jina_sync, st._search_bing_sync
try:
    os.environ['FREE_SEARCH_DDG_ENABLED'] = 'true'
    os.environ['FREE_SEARCH_BING_ENABLED'] = 'true'
    st._search_duckduckgo_sync = lambda *a, **k: (_ for _ in ()).throw(RuntimeError('ddg down'))
    st._search_duckduckgo_via_jina_sync = lambda *a, **k: (_ for _ in ()).throw(RuntimeError('jina down'))
    st._search_bing_sync = lambda *a, **k: [{'title': 'Bing result', 'url': 'https://example.com/b', 'snippet': 'ok'}]
    engine, rows = st.run_free_search_structured('fallback test', 3, 10)
    res['ddg_fails_bing_fallback'] = {'engine': engine, 'rows': rows}
    st._search_bing_sync = lambda *a, **k: (_ for _ in ()).throw(RuntimeError('bing down'))
    try:
        st.run_free_search_structured('all fail test', 3, 10)
        res['all_fail'] = {'raised': False}
    except RuntimeError as exc:
        res['all_fail'] = {'raised': True, 'message': str(exc)}
    os.environ['FREE_SEARCH_DDG_ENABLED'] = 'true'
    os.environ['FREE_SEARCH_BING_ENABLED'] = 'true'
    st._search_duckduckgo_sync = lambda *a, **k: []
    st._search_duckduckgo_via_jina_sync = lambda *a, **k: []
    st._search_bing_sync = orig_bing
    os.environ['FREE_SEARCH_DDG_ENABLED'] = 'false'
    os.environ['FREE_SEARCH_BING_ENABLED'] = 'false'
    try:
        st.run_free_search_structured('disabled test', 3, 10)
        res['all_disabled'] = {'raised': False}
    except RuntimeError as exc:
        res['all_disabled'] = {'raised': True, 'message': str(exc)}
finally:
    st._search_duckduckgo_sync, st._search_duckduckgo_via_jina_sync, st._search_bing_sync = orig_ddg, orig_jina, orig_bing
    for k, v in old.items():
        if v is None: os.environ.pop(k, None)
        else: os.environ[k] = v
OUT.write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding='utf-8')
print(json.dumps(res, ensure_ascii=False, indent=2))
