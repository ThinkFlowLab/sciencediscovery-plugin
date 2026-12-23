# 依赖 WorkSwarm 登记（联网搜索）

- 原版 SD：`3847d728a`；插件基线：`bc1e375`；宿主：WorkSwarm `v0.2.11.beta1`

## 要等 WS 的接口需求

| 编号 | SD 功能 | WS 现状（源码） | WS 需提供 | 估计工作量 |
| --- | --- | --- | --- | --- |
| R1 | 搜索缓存时间与完整搜索提供方配置（原版 B2/B1 部分） | `jiuwenswarm/common/config_panel/config_set_handlers.py:372-386` 只有免费引擎开关与密钥/env；`config.get` 无搜索缓存 TTL 字段；前端设置面板无缓存项 | 搜索缓存 TTL 配置字段与设置面板项 | 小 |
| R2 | 三类代理 CRUD/连通性测试、noProxy、Web 与 MCP 独立代理策略（原版 B3 / E2E-PROXY-01） | `config.get` 仅 `free_search_proxy_url` 文本（config_service.py:109、config_set_handlers.py:386）；前端设置无代理配置/连通性测试；`search_tools.py:107-135` 只 `FREE_SEARCH_PROXY_URL`+`NO_PROXY`；`openjiuwen/core/common/security/url_utils.py:34-140` 仅环境变量全局代理；无 MCP 独立代理字段 | 代理配置 CRUD/连通性测试 RPC 与设置页；Web/搜索/MCP 分模块代理策略字段（含 noProxy） | 中 |

## 可以不等 WS 的绕行

| 类别 | 内容 |
| --- | --- |
| 插件工具放行 | 在 `extension.ALLOWED` 兼容宿主两种命名（`web_search`/`web_fetch` 与 `free_search`/`fetch_webpage`/`mcp_*`），不改宿主 |
| 提示词适配 | `prompt_sd.workspace()` 按会话实际工具名替换提示词并声明无工具边界，不改宿主提示词 |
| 免费搜索代理绕过 | 使用宿主已有 `_should_bypass_free_search_proxy`/`NO_PROXY` 行为验证绕过，不新增插件代理实现 |

## 每一项卡在哪里

- B2 缓存 TTL：宿主无字段/UI，记 R1。
- B3/E2E-PROXY-01：宿主只有环境变量级代理与 `free_search_proxy_url`；代理 CRUD、连通性测试、Web 与 MCP 独立策略需宿主开放接口，记 R2。
- 其余搜索能力由宿主提供并验证；插件侧缺口（宿主工具名放行与提示词替换）c1 已补齐。

- **R3 设置校验与付费源范围**：0.9.245 真机 `config.set` 对未知键返回 `ok=true`（不更新字段），与 SD 设置 API 拒绝未知键/400 不等价；SD 付费源优先多供应商（含 Tavily/Exa/Brave/DeepSeek 等）与宿主 4 个付费 provider/插件不放行 `paid_search` 存在范围差异，需产品/宿主确认。
