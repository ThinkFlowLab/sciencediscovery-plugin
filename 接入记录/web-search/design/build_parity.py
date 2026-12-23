#!/usr/bin/env python3
import json
from collections import Counter
from pathlib import Path
ROOT=Path(__file__).resolve().parent
PLUGIN=Path("/home/administrator/workspace/agent/dev/sciencediscovery-plugin-worktrees/web-search/extensions/science-discovery")
DATA={
"A1":("等价","package/plugins/research/extension.py:64","方案确定直接使用宿主联网搜索；插件在 ALLOWED 放行宿主搜索/抓取工具，在 prompt_sd 中要求先检索再抓取",""),
"A2":("不适用","","插件环境不实现 SD 的 FreeSearchEngine 类型与并发集合；宿主有自己的免费引擎开关（FREE_SEARCH_DDG_ENABLED/BING）",""),
"A3":("不适用","","宿主 WorkSwarm 0.2.11.beta1 无 Keenable 免密钥搜索；不搬 SD 自研搜索实现",""),
"A4":("等价","package/plugins/research/extension.py:64","宿主 free_search/ fetch_webpage 提供 DuckDuckGo 及 Jina 读取能力；插件只透传工具名",""),
"A5":("等价","package/plugins/research/prompt_sd.py:58","宿主免费搜索支持 Bing 开关（FREE_SEARCH_BING_ENABLED）",""),
"A6":("等价","package/plugins/research/extension.py:64","宿主内部按自身顺序尝试免费引擎，用户得到检索结果；插件不复制并发竞速实现",""),
"A7":("不适用","","宿主无 Keenable 冷却机制，对应源不存在",""),
"A8":("等价","package/plugins/research/extension.py:64","宿主有 paid_search 与 Perplexity/Bocha/Serper/Jina 密钥配置；插件按科研提示词不主动放行 paid_search，由宿主设置页管理",""),
"A9":("不适用","","SD WebCache 不迁移；宿主负责自身请求与缓存，插件不维护搜索缓存",""),
"A10":("等价","package/plugins/research/extension.py:64","宿主 fetch_webpage 含公网 URL 校验（unsafe_public_https_url_reason）与权限上下文；插件不绕过宿主安全检查",""),
"A11":("等价","package/plugins/research/extension.py:64","宿主 fetch_webpage/free_search 自带网页正文提取与结果渲染；插件只使用 host 返回",""),
"B1":("等价","package/plugins/research/prompt_sd.py:58","宿主设置页提供免费搜索开关（设置→智能体→联网搜索），config.get/set 持久化；插件不重复做设置页",""),
"B2":("依赖宿主","","宿主配置面板无缓存时间 TTL 项（config.get 无 cache/search TTL 字段）；插件无接口可设","R1"),
"B3":("依赖宿主","","宿主 config.get 仅暴露 free_search_proxy_url 文本且前端无代理 CRUD/连通性测试；无 Web 与 MCP 独立代理策略配置","R2"),
"B4":("等价","package/plugins/research/extension.py:64","宿主 config.get/config.set 管理搜索开关与密钥字段（JINA/BOCHA/SERPER/PERPLEXITY），见 config_set_handlers.py:372-375,384-386",""),
"B5":("等价","package/plugins/research/extension.py:64","宿主配置面板校验未知键/值；插件不新增设置接口",""),
"C1":("不适用","","插件运行在 WorkSwarm 宿主内，不剥离宿主工具；只通过 ALLOWED 控制科研模式放行范围",""),
"C2":("可直接补齐","package/plugins/research/prompt_sd.py:58","原版替换提示词为自家工具名；插件改为按宿主实际工具名（free_search/fetch_webpage/web_search/web_fetch）替换工作区网页提示",""),
"C3":("不适用","","搜索开关全关时宿主不暴露搜索工具；插件由提示词声明无可用联网工具时不得声称已检索/已读网页",""),
"C4":("可直接补齐","package/plugins/research/extension.py:64","插件 ALLOWED 原缺少宿主实际工具名 free_search/mcp_free_search/mcp_fetch_webpage；已补齐并保持 paid_search 拒绝",""),
"D1":("可直接补齐","tests/test_web_search_host.py","新增插件测试覆盖 host 工具名放行、付费搜索拒绝、提示词按实际工具名替换与无工具声明",""),
"D2":("可直接补齐","tests/test_web_search_host.py","同上，新增测试覆盖搜索/抓取工具组合与不可用分支",""),
"D3":("可直接补齐","tests/test_web_search_host.py","新增测试覆盖 permitted 与提示词分支；宿主设置 API 真机证据单列",""),
}
def main():
    inv=json.loads((ROOT/"web_search_features.json").read_text(encoding="utf-8"))
    items=inv["items"]; assert {i["id"] for i in items}==set(DATA)
    counts=Counter(v[0] for v in DATA.values())
    out=[]
    for it in items:
        j,loc,note,need=(DATA[it["id"]]+("",))[:4] if len(DATA[it["id"]])==3 else DATA[it["id"]]
        if loc and ":" in loc:
            f,line=loc.rsplit(":",1); p=PLUGIN/f; assert p.is_file(), f
            assert int(line)<=len(p.read_text(encoding="utf-8").splitlines()), loc
        elif loc:
            p=PLUGIN/loc; assert p.is_file(), loc
        out.append({**it,"judgment":j,"plugin_location":loc,"note":note,"host_need":need})
    (ROOT/"web_search_parity.json").write_text(json.dumps({"upstream_commit":inv["upstream"]["commit"],"plugin_baseline":"bc1e375 (0.9.244)","counts":dict(counts),"items":out},ensure_ascii=False,indent=2),encoding="utf-8")
    md=["# 联网搜索 - 能力对照表（阶段 2）","",f"- 原版 SD `{inv['upstream']['commit']}`；插件基线 `bc1e375`（0.9.244）；共 {len(out)} 项","- 判断："+"、".join(f"{k} {v}" for k,v in sorted(counts.items())),"","| 编号 | 功能点 | 判断 | 插件现状（源码位置） | 说明 | 宿主接口需求 |","| --- | --- | --- | --- | --- | --- |"]
    for x in out:
        md.append(f"| {x['id']} | {x['description']} | {x['judgment']} | {('`'+x['plugin_location']+'`') if x['plugin_location'] else '—'} | {x['note']} | {x['host_need'] or '—'} |")
    (ROOT/"web_search_parity.md").write_text("\n".join(md)+"\n",encoding="utf-8")
    print("ok",dict(counts))
if __name__=="__main__": main()
