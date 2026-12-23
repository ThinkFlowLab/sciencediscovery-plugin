# ScienceDiscovery plugin E2E acceptance

这个目录按照原版 `sciencediscovery_github` 的 E2E 组织方式整理插件验收用例：

- 用例按**用户目标/场景**组织在 `specs/*.spec.ts`（Playwright Test）；
- 每个 spec 顶部用 `E2E-META` 注释记录 Purpose / Steps / Environment / Type / LLM / MCP / Credentials / CostSideEffects；
- 用 Playwright 原生 tag 标记：`@real`、`@category:e2e`、`@os:linux`、`@arch:amd64`、`@model:none|real`、`@tier:l3`；
- 部分通过/受限用例与已通过用例放在同一套 E2E 中，通过 tag 区分：
  - `@status:partial` + `@blocked_by:<WS-ID>`：部分通过，阻塞于对应 WorkSwarm 需求；
  - `@status:restricted` + `@blocked_by:<WS-ID>`：受限待宿主接口；
  - 当前部分通过用例使用 `test.fail(...)`（Playwright 期望失败）或带 `BLOCKED`/`CAPABILITY_NOT_PRESENT` annotation 的 `test.skip`。WorkSwarm 修复后，`test.fail` 用例会变成 “passed unexpectedly” 而失败，提示去掉 `test.fail` 与 `partial`/`blocked_by` 标记并转正为普通 E2E；`restricted` 用例补齐断言后同样转正；
- 测试自己在 `finally` 清理创建的 custom MCP、搜索开关状态等，避免污染本机 WorkSwarm。

## 当前 MCP 用例

| 用例 | 状态 | 说明 |
| --- | --- | --- |
| `E2E-MCP-01` | real（通过） | 注册/连接本地 mock STDIO MCP，调用返回 `nonce-mcp-7f3a91` |
| `E2E-MCP-02` | real + partial | Secret 调用通过；`mcp.show`/state.json 脱敏断言标记 `@blocked_by:WS-MCP-07` |
| `E2E-MCP-03` | real + partial | 删除路径通过；禁用后工具不可调用标记 `@blocked_by:WS-MCP-08` |
| `E2E-MCP-04` | real + partial | 连接器 UI JSON 粘贴单条导入通过；批量导入/草稿重试/一键启停标记 `@blocked_by:WS-MCP-01` |
| `E2E-MCP-05` | real（通过） | 本机 mock OAuth 生命周期脚本（宿主 `OAuthFlowManager` 真实代码） |
| `E2E-MCP-06` | restricted | `@blocked_by:WS-MCP-02`（宿主无会话/项目来源优先级查询接口） |
| `PLG-MCP-01` | real（通过） | 三服务 connected，工具数 40/5/7，`europe-pmc_*` 工具名 |
| `E2E-WEB-01` | real + partial | 免费 DuckDuckGo 开关持久化、密钥 password 输入通过；付费源检索/回退标记 `@status:partial @external:paid-key` |

## 环境变量

```bash
WS_BASE_URL=http://localhost:5173              # WorkSwarm Web UI
WS_WS_URL=ws://127.0.0.1:19000/ws              # WorkSwarm gateway WebSocket
WS_PYTHON=/path/to/workwarm/venv/bin/python    # WorkSwarm venv python（需可 import mcp）
WS_DATA_DIR=/path/to/workwarm/jw-data          # 可选：E2E-MCP-02 检查 state.json 明文 Secret
WS_SEARCH_PROVIDER_KEY=...                     # 可选：E2E-WEB-01 付费搜索源验证
```

## 运行

```bash
cd e2e/plugin-acceptance
npm install
npx playwright install chromium

npm run test:list       # 只收集用例，不执行
npm run test            # 运行已通过的 real 用例
npm run test:partial    # 单独重跑部分通过/待宿主修复的用例
npm run test:restricted # 查看/运行受限用例（当前会以 BLOCKED annotation skip）
```

依赖修复后复验流程：
1. 安装新的 WorkSwarm/插件构建，设置上面的环境变量；
2. 运行 `npm run test:partial`，检查 `@blocked_by` 对应用例是否从期望失败变为 unexpected pass；
3. 对应问题修好后，去掉对应 test 的 `test.fail(...)`、`test.skip(...)`、`@status:partial`/`@blocked_by` tag，并把断言保留为普通 real E2E；
4. 更新验收结果文档与接口需求表的 `确认情况`/`issue号`。
