# 联网搜索 - 原版功能盘点（阶段 1）

- 原版 SD：`3847d728a`；共 23 项；分组：A 11、B 5、C 4、D 3

| 编号 | 分组 | 功能点 | 原版出处 | 原版测试用例 |
| --- | --- | --- | --- | --- |
| A1 | A | 产品 web_search/web_fetch 工具注册与工作区接入 | `packages/data-source/src/web/workspace-tools.ts`（`export function createWebWorkspaceTools`） | — |
| A2 | A | 免费搜索引擎类型、顺序、并发集合与兜底集合 | `packages/schema/src/web.ts`（`export const FREE_SEARCH_RACE`） | — |
| A3 | A | Keenable 免密钥搜索适配（X-Keenable-Title、结果映射） | `packages/data-source/src/web/native/free-engines.ts`（`export async function searchKeenable`） | — |
| A4 | A | DuckDuckGo 搜索及 Jina 中转 | `packages/data-source/src/web/native/free-engines.ts`（`duckduckgo_jina_search_template`） | — |
| A5 | A | Bing 兜底搜索 | `packages/data-source/src/web/native/free-engines.ts`（`bing.`） | — |
| A6 | A | 免费引擎并发竞速：先成功者胜出并取消另一路 | `packages/data-source/src/web/broker.ts`（`Promise.race(pending.values())`） | — |
| A7 | A | Keenable 429 冷却：按 resets_at 跳过 | `packages/data-source/src/web/broker.ts`（`keenableCooldownUntil`） | — |
| A8 | A | 付费搜索供应商（Perplexity/Bocha/Serper/Jina/DeepSeek） | `packages/schema/src/web.ts`（`PaidSearchProvider`） | — |
| A9 | A | Web 结果缓存键与缓存类 | `packages/data-source/src/web/cache.ts`（`export class WebCache`） | — |
| A10 | A | URL 公网校验与 SSRF 防护 | `packages/data-source/src/web/native/url-guard.ts`（`export async function assertPublicUrl`） | — |
| A11 | A | 页面抓取与正文提取 | `packages/data-source/src/web/native/fetch.ts`（`export async function fetchJina`） | — |
| B1 | B | 设置页免费引擎开关与隐私说明 | `apps/desktop/src/views/settings/WebSearchSettings.tsx`（`settings.freeSearchEngines`） | — |
| B2 | B | 设置页缓存时间配置 | `apps/desktop/src/views/settings/WebSearchSettings.tsx`（`cacheHeading`） | — |
| B3 | B | 代理配置入口（原版已移出页面的说明） | `apps/desktop/src/views/settings/WebSearchSettings.tsx`（`proxyMoved`） | — |
| B4 | B | Web 配置适配器：字段、读取、补丁与校验 | `services/api/src/configuration/web-adapter.ts`（`export function webConfigurationFields`） | — |
| B5 | B | 设置 API 校验：未知引擎/字段返回 400 | `services/api/src/web-settings-api.test.ts`（`unknown free search engine`） | — |
| C1 | C | JiuwenSwarm 后端隐藏宿主自带网页工具 | `services/api/src/agent-run/jiuwenswarm-agent.ts`（`hiddenJiuwenSwarmTools`） | — |
| C2 | C | 提示词改用产品 web_search/web_fetch 并忽略宿主推荐 | `services/api/src/agent-run/jiuwenswarm-agent.ts`（`ScienceDiscovery's `web_search` and `web_fetch` tools`） | — |
| C3 | C | 联网权限关闭的会话不暴露搜索/抓取工具 | `services/api/src/agent-run/jiuwenswarm-agent.ts`（`a run without web_search or web_fetch`） | — |
| C4 | C | 产品工具名与宿主工具名映射表 | `services/api/src/agent-run/jiuwenswarm-agent.ts`（`export const JIUWENSWARM_WEB_TOOLS`） | — |
| D1 | D | 原版搜索引擎适配测试 | `packages/data-source/src/web/native/providers.test.ts`（`test(`） | — |
| D2 | D | 原版供应商契约测试 | `packages/data-source/src/web/native/provider-contract.test.ts`（`test(`） | — |
| D3 | D | 原版设置 API 测试 | `services/api/src/web-settings-api.test.ts`（`test(`） | — |
