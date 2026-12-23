#!/usr/bin/env python3
"""Original SD web search inventory (stage 1)."""
import json
from collections import Counter, defaultdict
from pathlib import Path
ROOT=Path(__file__).resolve().parent
SD=Path("/home/administrator/workspace/agent/dev/sciencediscovery_github")
ITEMS=[
("A1","A","产品 web_search/web_fetch 工具注册与工作区接入","packages/data-source/src/web/workspace-tools.ts","export function createWebWorkspaceTools","packages/data-source/src/broker.test.ts::"),
("A2","A","免费搜索引擎类型、顺序、并发集合与兜底集合","packages/schema/src/web.ts","export const FREE_SEARCH_RACE","packages/schema/src/evolve-budget.test.ts::"),
("A3","A","Keenable 免密钥搜索适配（X-Keenable-Title、结果映射）","packages/data-source/src/web/native/free-engines.ts","export async function searchKeenable","packages/data-source/src/web/native/providers.test.ts::"),
("A4","A","DuckDuckGo 搜索及 Jina 中转","packages/data-source/src/web/native/free-engines.ts","duckduckgo_jina_search_template","packages/data-source/src/web/native/providers.test.ts::"),
("A5","A","Bing 兜底搜索","packages/data-source/src/web/native/free-engines.ts","bing.","packages/data-source/src/web/native/providers.test.ts::"),
("A6","A","免费引擎并发竞速：先成功者胜出并取消另一路","packages/data-source/src/web/broker.ts","Promise.race(pending.values())","packages/data-source/src/broker.test.ts::"),
("A7","A","Keenable 429 冷却：按 resets_at 跳过","packages/data-source/src/web/broker.ts","keenableCooldownUntil","packages/data-source/src/broker.test.ts::"),
("A8","A","付费搜索供应商（Perplexity/Bocha/Serper/Jina/DeepSeek）","packages/schema/src/web.ts","PaidSearchProvider","packages/data-source/src/web/native/providers.test.ts::"),
("A9","A","Web 结果缓存键与缓存类","packages/data-source/src/web/cache.ts","export class WebCache","packages/data-source/src/cache.test.ts::"),
("A10","A","URL 公网校验与 SSRF 防护","packages/data-source/src/web/native/url-guard.ts","export async function assertPublicUrl","packages/data-source/src/web/native/provider-contract.test.ts::"),
("A11","A","页面抓取与正文提取","packages/data-source/src/web/native/fetch.ts","export async function fetchJina","packages/data-source/src/web/native/provider-contract.test.ts::"),
("B1","B","设置页免费引擎开关与隐私说明","apps/desktop/src/views/settings/WebSearchSettings.tsx","settings.freeSearchEngines","services/api/src/web-settings-api.test.ts::"),
("B2","B","设置页缓存时间配置","apps/desktop/src/views/settings/WebSearchSettings.tsx","cacheHeading","services/api/src/web-settings-api.test.ts::"),
("B3","B","代理配置入口（原版已移出页面的说明）","apps/desktop/src/views/settings/WebSearchSettings.tsx","proxyMoved","services/api/src/configuration/web-adapter.integration.test.ts::"),
("B4","B","Web 配置适配器：字段、读取、补丁与校验","services/api/src/configuration/web-adapter.ts","export function webConfigurationFields","services/api/src/configuration/web-adapter.integration.test.ts::"),
("B5","B","设置 API 校验：未知引擎/字段返回 400","services/api/src/web-settings-api.test.ts","unknown free search engine","services/api/src/web-settings-api.test.ts::"),
("C1","C","JiuwenSwarm 后端隐藏宿主自带网页工具","services/api/src/agent-run/jiuwenswarm-agent.ts","hiddenJiuwenSwarmTools","services/api/src/agent-run/jiuwenswarm-agent.test.ts::"),
("C2","C","提示词改用产品 web_search/web_fetch 并忽略宿主推荐","services/api/src/agent-run/jiuwenswarm-agent.ts","ScienceDiscovery's `web_search` and `web_fetch` tools","services/api/src/agent-run/jiuwenswarm-agent.test.ts::"),
("C3","C","联网权限关闭的会话不暴露搜索/抓取工具","services/api/src/agent-run/jiuwenswarm-agent.ts","a run without web_search or web_fetch","services/api/src/agent-run/jiuwenswarm-agent.test.ts::"),
("C4","C","产品工具名与宿主工具名映射表","services/api/src/agent-run/jiuwenswarm-agent.ts","export const JIUWENSWARM_WEB_TOOLS","services/api/src/agent-run/jiuwenswarm-agent.test.ts::"),
("D1","D","原版搜索引擎适配测试","packages/data-source/src/web/native/providers.test.ts","test(","packages/data-source/src/web/native/providers.test.ts::"),
("D2","D","原版供应商契约测试","packages/data-source/src/web/native/provider-contract.test.ts","test(","packages/data-source/src/web/native/provider-contract.test.ts::"),
("D3","D","原版设置 API 测试","services/api/src/web-settings-api.test.ts","test(","services/api/src/web-settings-api.test.ts::"),
]
def main():
    ids=[x[0] for x in ITEMS]; assert len(ids)==len(set(ids))
    groups=defaultdict(list)
    for x in ITEMS: groups[x[1]].append(x[0])
    for g,v in groups.items(): assert v==[f"{g}{i}" for i in range(1,len(v)+1)]
    descs=[x[2] for x in ITEMS]; assert len(descs)==len(set(descs))
    for i,g,d,rel,anchor,test in ITEMS:
        p=SD/rel; assert p.is_file(), rel
        assert anchor in p.read_text(encoding="utf-8",errors="ignore"), (rel,anchor)
        if test and "::" in test and not test.endswith("::"):
            tf,tn=test.split("::",1); tp=SD/tf; assert tp.is_file(), tf
            if tn: assert tn in tp.read_text(encoding="utf-8",errors="ignore"), test
    payload={"upstream":{"repo":"openJiuwen-ai/sciencediscovery","commit":"3847d728a"},"feature":"联网搜索","total":len(ITEMS),"items":[{"id":i,"group":g,"description":d,"source":f"{rel}:{anchor}","upstream_test":t} for i,g,d,rel,anchor,t in ITEMS]}
    (ROOT/"web_search_features.json").write_text(json.dumps(payload,ensure_ascii=False,indent=2),encoding="utf-8")
    lines=["# 联网搜索 - 原版功能盘点（阶段 1）","",f"- 原版 SD：`3847d728a`；共 {len(ITEMS)} 项；分组："+"、".join(f"{g} {len(v)}" for g,v in sorted(groups.items())),"","| 编号 | 分组 | 功能点 | 原版出处 | 原版测试用例 |","| --- | --- | --- | --- | --- |"]
    for i,g,d,rel,anchor,test in ITEMS:
        lines.append(f"| {i} | {g} | {d} | `{rel}`（`{anchor}`） | {('`'+test+'`') if test and not test.endswith('::') else '—'} |")
    (ROOT/"web_search_features.md").write_text("\n".join(lines)+"\n",encoding="utf-8")
    print("ok",len(ITEMS),dict(Counter(x[1] for x in ITEMS)))
if __name__=="__main__": main()
