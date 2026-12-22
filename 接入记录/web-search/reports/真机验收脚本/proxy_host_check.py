#!/usr/bin/env python3
"""Verify host proxy/no-proxy bypass rules using the installed host 0.2.11.beta1 modules."""
import json, os, sys
from pathlib import Path
OUT = Path('/home/administrator/workspace/agent/dev/sciencediscovery-plugin-worktrees/web-search/接入记录/web-search/reports/真机证据-20261222')
from jiuwenswarm.agents.harness.common.tools import search_tools as st
from openjiuwen.core.common.security.url_utils import UrlUtils

res = {}
old = {k: os.environ.get(k) for k in ('FREE_SEARCH_PROXY_URL','NO_PROXY','no_proxy','http_proxy','https_proxy','HTTP_PROXY','HTTPS_PROXY')}
try:
    os.environ['FREE_SEARCH_PROXY_URL'] = 'http://127.0.0.1:3128'
    os.environ['NO_PROXY'] = 'localhost,.huawei.com'
    os.environ.pop('no_proxy', None)
    res['free_search_proxy'] = {
        'external_bypass': st._should_bypass_free_search_proxy('https://duckduckgo.com/html/'),
        'localhost_bypass': st._should_bypass_free_search_proxy('http://localhost:8000/x'),
        'huawei_bypass': st._should_bypass_free_search_proxy('https://x.huawei.com/a'),
        'external_applied': st._apply_free_search_proxy('https://duckduckgo.com/html/', {}),
        'local_applied': st._apply_free_search_proxy('http://localhost:8000/x', {}),
    }
    os.environ.pop('FREE_SEARCH_PROXY_URL', None)
    res['free_search_no_proxy_configured'] = st._should_bypass_free_search_proxy('https://duckduckgo.com/html/')

    os.environ['http_proxy'] = os.environ['https_proxy'] = 'http://127.0.0.1:3128'
    os.environ['HTTP_PROXY'] = os.environ['HTTPS_PROXY'] = 'http://127.0.0.1:3128'
    os.environ['NO_PROXY'] = 'localhost,.example.org'
    os.environ.pop('no_proxy', None)
    res['global_proxy'] = {
        'external': UrlUtils.get_proxy_url('https://duckduckgo.com/html/'),
        'localhost': UrlUtils.get_proxy_url('http://localhost:8000/x'),
        'no_proxy_suffix': UrlUtils.get_proxy_url('https://api.example.org/v1'),
    }
    for k in ('http_proxy','https_proxy','HTTP_PROXY','HTTPS_PROXY','NO_PROXY'):
        os.environ.pop(k, None)
    res['global_proxy']['unconfigured'] = UrlUtils.get_proxy_url('https://duckduckgo.com/html/')
finally:
    for k, v in old.items():
        if v is None: os.environ.pop(k, None)
        else: os.environ[k] = v
(OUT / 'proxy_host_check.json').write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding='utf-8')
print(json.dumps(res, ensure_ascii=False, indent=2))
