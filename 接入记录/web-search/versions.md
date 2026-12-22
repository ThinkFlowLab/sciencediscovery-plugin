# 版本记录（联网搜索）

- 原版 SD：`3847d728a`；插件基线：`bc1e375`（0.9.244）；宿主：WorkSwarm `v0.2.11.beta1`
- 分支：`feat/web-search-parity`（worktree `worktrees/web-search`）

| 提交 | 内容 | 退回方式 |
| --- | --- | --- |
| `9e30c5b` | c1 `ALLOWED` 放行宿主 free_search/mcp_free_search/mcp_fetch_webpage，`prompt_sd.workspace` 按实际工具名替换并声明无工具边界；新增 `tests/test_web_search_host.py` | `git revert 9e30c5b` |
| `52149f1` | 阶段 1–4 文档与脚本 | `git revert 52149f1` |
| `a7989c1` | 版本升到 0.9.245 | `git revert a7989c1` |

构建：`ScienceDiscovery-0.9.245.zip`，SHA-256 `e91288aef568d3d6c22fb18478fd0724c8cce6aa3073cf228ac3e57d379ba9c0`。
