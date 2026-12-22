# 教训（联网搜索）

1. 方案写「直接使用宿主 web_search/web_fetch」不等于插件已放行：宿主 0.2.11.beta1 实际对外工具名是 `free_search`/`fetch_webpage`（另有 `mcp_*` 命名），必须读宿主源码/日志核对实际工具名，否则科研模式 `tool.check` 会把宿主搜索当未授权工具拒绝。
2. 付费搜索 `paid_search` 按科研提示词保持拒绝（不加入 ALLOWED），免费搜索与抓取放行。
3. 提示词要按会话实际提供的工具名替换（`web_search`/`free_search`/`mcp_free_search` 与 `web_fetch`/`fetch_webpage`/`mcp_fetch_webpage`），无工具时明确声明不可用，不能只写死旧名。
4. 代理验证要区分宿主已有能力（`FREE_SEARCH_PROXY_URL`+`NO_PROXY`、全局 `http(s)_proxy`）与宿主缺失能力（三类代理 CRUD/连通性测试/Web 与 MCP 独立策略），后者归依赖宿主接口。
