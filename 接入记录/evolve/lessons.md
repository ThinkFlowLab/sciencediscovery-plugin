# Evolve 接入教训

1. **方案文档的接口结论必须回 WS 源码核对。** 方案称 `ops.session.usage` 只有 context 估算，实际 `v0.2.11.beta1` 已返回 context+最近 turn 并有 `context.usage.updated` 事件；以源码为准记录冲突（R5）。
2. **测试导入路径与脚本运行导入路径会产生两份模块状态。** `package.plugins.research.*` 与 `research.*` 同时存在时，注册表、全局缓存会分裂；`runtime_server.py` 改为相对导入优先、脚本直跑回退，避免生产/测试行为不一致。
3. **新增工具会改变既有契约测试的计数断言。** 新增 `clear_evolve_memory` 后既有 `test_native_cards` 的 12→13 需要同步更新，并在提交说明中写清功能点编号。
4. **生成式对照表行号锚点会随开发漂移。** 修改 `extension.py` 的 UI 分支后，`build_parity.py` 的锚点需要同步更新并重跑脚本，不能沿用旧锚点。
5. **全量测试受构建产物与沙箱环境影响。** 基线 3 个 ERROR 中 2 个是未构建 ZIP（阶段 7 构建后自动消失），1 个是本机 bwrap 无法访问宿主 venv python；记录基线名单而不是直接说“全量通过”。
6. **把“真机未验证”与“受限待宿主接口”分开写。** 本轮未装共享宿主，不能用单元测试结果替代真机截图；报告里逐条标明状态与原因。
