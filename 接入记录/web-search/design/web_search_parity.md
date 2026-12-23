# 联网搜索 - 能力对照表（阶段 2 / 实施后 + 对齐审计修正）

- 原版 SD `3847d728a`；插件基线 `bc1e375`；共 23 项；对齐审计后判断：不适用 12、依赖宿主 7、等价 4
- 审计说明：原 parity 将 SD 自研搜索实现与宿主能力混为“等价/一致”（如并发竞速、付费源、设置校验、原版测试）。审计后：SD 自研实现不移植项标不适用，宿主缺失/不等价项标依赖宿主；仅保留经实际验证有相同用户结果的 Bing 兜底、抓取正文、提示词/工具映射等少量等价项。E2E-WEB-01 验证宿主搜索/抓取核心能力，不代表 SD 自研搜索引擎/缓存/付费源实现等价。

| 编号 | 功能点 | 判断（审计后） | 插件现状（源码位置） | 说明 | 宿主接口需求 |
| --- | --- | --- | --- | --- | --- |
| A1 | 产品 web_search/web_fetch 工具注册与工作区接入 | 不适用 | `package/plugins/research/extension.py:64` | 原版为 SD 自研产品 web_search/web_fetch 工具注册与工作区接入；插件不移植该工具实现，直接使用宿主 free_search/fetch_webpage（工具名、schema、输出文本均不同）；插件仅负责 ALLOWED 放行与提示词适配，不主张与 SD 工具契约等价 | — |
| A2 | 免费搜索引擎类型、顺序、并发集合与兜底集合 | 不适用 | — | 插件不移植 SD 的 FreeSearchEngine 类型、并发集合与兜底集合；宿主自带免费引擎开关与自身顺序 | — |
| A3 | Keenable 免密钥搜索适配（X-Keenable-Title、结果映射） | 不适用 | — | 宿主 WorkSwarm 0.2.11.beta1 无 Keenable 免密钥搜索；不搬 SD 自研搜索实现 | — |
| A4 | DuckDuckGo 搜索及 Jina 中转 | 不适用 | `package/plugins/research/extension.py:64` | SD 自研 DuckDuckGo/Jina 中转实现未移植；宿主 free_search 虽含 DuckDuckGo/Jina 路径，但顺序、超时与结果格式不同；本轮仅验证宿主真实检索可用，不主张实现等价 | — |
| A5 | Bing 兜底搜索 | 等价 | `package/plugins/research/prompt_sd.py:58` | 原版免费引擎失败后兜底 Bing；宿主 run_free_search_structured 在 DuckDuckGo/Jina 失败后尝试 Bing，search_fallback_check.json 已验证兜底结果；仅兜底顺序/并发模型不同，用户得到 Bing 检索结果 | — |
| A6 | 免费引擎并发竞速：先成功者胜出并取消另一路 | 不适用 | `package/plugins/research/extension.py:64` | 原版并发竞速、先成功者胜出并取消另一路；宿主 free_search 顺序尝试、无并发竞速/取消语义；不移植也不主张等价 | — |
| A7 | Keenable 429 冷却：按 resets_at 跳过 | 不适用 | — | 宿主无 Keenable 冷却机制，对应源不存在 | — |
| A8 | 付费搜索供应商（Perplexity/Bocha/Serper/Jina/DeepSeek） | 依赖宿主 | `package/plugins/research/extension.py:64` | 范围差异：原版付费源优先（Tavily/Exa/Brave/DeepSeek 等多供应商）；宿主有 paid_search 与 Perplexity/Bocha/Serper/Jina 密钥字段，但插件科研提示词明确不放行 paid_search，且供应商集合不同；需产品/宿主确认付费源范围与开放策略 | — |
| A9 | Web 结果缓存键与缓存类 | 不适用 | — | SD WebCache 不迁移；宿主负责自身请求与缓存，插件不维护搜索缓存 | — |
| A10 | URL 公网校验与 SSRF 防护 | 依赖宿主 | `package/plugins/research/extension.py:64` | SD assertPublicUrl/url-guard 自研防护未移植；宿主 fetch_webpage 有 unsafe_public_https_url_reason 与权限上下文，但未逐条核对与 SD SSRF 规则等价，free_search 结果链接也未逐条校验；安全边界依赖宿主策略 | — |
| A11 | 页面抓取与正文提取 | 等价 | `package/plugins/research/extension.py:64` | 原版页面抓取并提取正文；宿主 fetch_webpage 提供页面抓取/正文提取，真机抓取 python.org 成功并返回页面标题/正文；SD 多 provider 抓取实现不同，仅验证宿主基本抓取结果，不主张源码级等价 | — |
| B1 | 设置页免费引擎开关与隐私说明 | 依赖宿主 | `package/plugins/research/prompt_sd.py:58` | 宿主设置页提供 DuckDuckGo/Bing 免费开关与 Jina/博查/Perplexity/Serper key 字段；无 SD Keenable 开关、隐私说明和缓存时间项；插件不重复做设置页 | — |
| B2 | 设置页缓存时间配置 | 依赖宿主 | — | 宿主配置面板无缓存时间 TTL 项（config.get 无 cache/search TTL 字段）；插件无接口可设 | R1 |
| B3 | 代理配置入口（原版已移出页面的说明） | 依赖宿主 | — | 宿主 config.get 仅暴露 free_search_proxy_url 文本且前端无代理 CRUD/连通性测试；无 Web 与 MCP 独立代理策略配置 | R2 |
| B4 | Web 配置适配器：字段、读取、补丁与校验 | 依赖宿主 | `package/plugins/research/extension.py:64` | 宿主 config.get/config.set 管理搜索开关与部分密钥字段，但字段集、校验与 SD web-adapter 不等价；插件不新增设置接口 | — |
| B5 | 设置 API 校验：未知引擎/字段返回 400 | 依赖宿主 | `package/plugins/research/extension.py:64` | 真机验证 config.set 对未知键 free_search_unknown_field_xyz 返回 ok=true（不更新字段），与 SD 设置 API 拒绝未知键/400 不等价；需宿主补校验/错误语义 | — |
| C1 | JiuwenSwarm 后端隐藏宿主自带网页工具 | 不适用 | — | 插件运行在 WorkSwarm 宿主内，不剥离宿主工具；只通过 ALLOWED 控制科研模式放行范围 | — |
| C2 | 提示词改用产品 web_search/web_fetch 并忽略宿主推荐 | 等价 | `package/plugins/research/prompt_sd.py:58` | 原版替换提示词为产品工具名并忽略宿主推荐；插件按宿主实际工具名（free_search/fetch_webpage 及旧名）替换工作区网页提示并声明无工具边界；用户结果均为模型使用当前可用工具并遵守先检索再抓取；实现方式不同（不隐藏宿主工具，C1 不适用），不主张源码等价 | — |
| C3 | 联网权限关闭的会话不暴露搜索/抓取工具 | 不适用 | — | 搜索开关全关时宿主不暴露搜索工具；插件由提示词声明无可用联网工具时不得声称已检索/已读网页 | — |
| C4 | 产品工具名与宿主工具名映射表 | 等价 | `package/plugins/research/extension.py:64` | 原版维护产品工具名与宿主工具名映射；插件 ALLOWED 补齐宿主实际工具名并保留旧名兼容、拒绝 paid_search；映射形态不同但目的相同（模型可调用可用网页工具），不主张原版映射表一致 | — |
| D1 | 原版搜索引擎适配测试 | 不适用 | `tests/test_web_search_host.py` | 原版测试针对 SD 自研搜索引擎适配；插件未移植、未运行原版测试；tests/test_web_search_host.py 仅验证插件放行/提示词契约，宿主搜索行为由外部脚本与真机验证 | — |
| D2 | 原版供应商契约测试 | 不适用 | `tests/test_web_search_host.py` | 原版供应商契约测试针对 SD broker；插件未移植 SD 搜索实现，未运行原版测试；宿主搜索契约通过 search_fallback_check/proxy_host_check 与真机验证 | — |
| D3 | 原版设置 API 测试 | 不适用 | `tests/test_web_search_host.py` | 原版设置 API 测试针对 SD web-settings API；插件设置接口复用宿主，未运行原版测试；宿主设置行为由 web_config_real 与源码核对 | — |
