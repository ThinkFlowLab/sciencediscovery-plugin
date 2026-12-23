# 依赖 WorkSwarm 登记（Evolve）

- 插件基线：`bc1e375`（0.9.244）；分支 `feat/evolve-parity`
- 宿主：WorkSwarm `v0.2.11.beta1`（`/home/administrator/workspace/agent/dev/workswarm-trial/venv/lib/python3.12/site-packages`）

本文件分两部分：阶段 3 判「依赖宿主」的接口需求（R1–R5，详见 `D1_分类定路与开发顺序.md` 第三节），以及阶段 5 每个提交收尾时的依赖检查记录。

## 一、要等 WS 的接口需求

| 编号 | SD 功能 | WS 现状（源码文件:行号） | WS 需提供 | 估计工作量 |
| --- | --- | --- | --- | --- |
| R1 | 会话轨迹视图/导出、Evolve/Idea Tree 事件进入 Session 轨迹 | `jiuwenswarm/common/schema/message.py:362-371` 有 10 个 `trajectory.*` RPC；`jiuwenswarm/server/trajectory/host.py:91` `TrajectoryHost`；默认关闭 `jiuwenswarm/observability/config.py:140`；插件 Ops 无 trajectory 命名空间 | 插件 Ops/事件：轨迹读取、追加自定义事件族、NDJSON 导出 | 中 |
| R2 | npu_job 评分域（D17/D18）、Runner 代理（H12） | 插件 Ops 只有 agent/fs/mcp/session/state/store/tool/ui 等；无 Runner/NPU 作业 Ops | Runner/NPU 作业提交、状态、取消与权限 epoch 接口 | 大 |
| R3 | 删除会话/项目时停止 live 搜索（H13） | `jiuwenswarm/extensions_v2/event_types/session_end.py` 等存在会话事件，无删除事件/查询；插件未监听 | `session.deleted`/`project.deleted` 事件或生命周期查询 | 小 |
| R4 | 脱离单轮/重启持久的 Evolve 后台任务 | `jiuwenswarm/common/schema/message.py` 有 cron/schedule RPC，但插件无 schedule/cron/heartbeat Ops | schedule/heartbeat 与完成/失败/超时单次唤醒接口 | 大 |
| R5 | 会话逐轮用量与设置用量对账（K1–K5、E2E-USAGE-01） | 已有 `ops.session.usage`（`jiuwenswarm/extensions_v2/handler_ops/session_ops.py:175,204`，返回 context + 最近 turn）与 `context.usage.updated`（`jiuwenswarm/extensions_v2/event_types/context_usage.py:27,35`）；`models.*`/`model_groups.*` 为 RPC 非 Ops（`message.py:79-90`） | 如需插件面板：逐轮用量列表与按日聚合查询 Ops；否则复用宿主设置页 | 中 |

## 二、每一项卡在哪里

| 编号 | 插件现状与卡点 | 原版怎么验证 | 没能核实的 |
| --- | --- | --- | --- |
| R1 | 插件只能渲染自己的回放阅读器（`reader/Replay.tsx`、`extension.py` `@experiment`），不能读写宿主轨迹库 | 原版桌面 Trajectory 视图切到同一 Run 时间线并导出 NDJSON（`apps/desktop/tests/trajectory-*.test.ts`） | 宿主 `trajectory_ui` 开启后的真实导出格式与插件事件接入点 |
| R2 | `sciencediscovery_evolve/npu_job.py` 在包内但 `programs.py` 无 npu_job 入口；`agent_tools.run_shell` 只支持前台 bash | 原版 `test_npu_direction.py`、`runner-proxy.test.ts` | 宿主管线 NPU 作业接口语义 |
| R3 | 扩展未注册删除事件；任务在扩展事件处理协程内运行，依赖宿主取消/超时 | 原版 `deletion.test.ts` | 宿主删除会话时是否取消进行中的插件 handler |
| R4 | `extension.launch` 在事件处理期间 await 运行；状态存宿主 StateRef | 原版 orchestrator 持久化 + 客户端重连 | 宿主事件处理协程跨轮次/重启的行为 |
| R5 | 插件未调用 `ops.session.usage`/未注册 `context.usage.updated`；无独立用量页 | 原版 `turn-usage.test.tsx`、`model-usage-settings.test.tsx` | 宿主设置页实际展示与今日增量统计口径 |

## 三、可以不等 WS 的绕行

| 受限处 | WS 现状（源码） | 插件怎么绕 | 如果 WS 开放后怎么简化 |
| --- | --- | --- | --- |
| Evolve 运行进度与结果在宿主侧展示 | 无无持久后台任务接口；宿主 UI 槽位可用 | 插件把 progress/experiment 保存在会话 StateRef（`recovery.py` FIELDS 含 `design`/`experiments`），通过 `ops.ui.render` 重绘；断线续传在插件 MCP 任务内实现（c4） | 若宿主提供 schedule/持久任务，可直接注册后台任务并接收终态通知 |
| 会话轨迹中查看 Evolve | 无 trajectory Ops | 提供插件自有回放阅读器 `@experiment` 与搜索回放数据（`search_service.replay`）；研究包/成果版本导出可复算记录 | 若宿主开放 trajectory 写入，把事件族转发到宿主时间线并删除自有回放导出 |
| 模型凭证与用量 | 插件模型调用走宿主模型工厂（`assist.configured_model`） | 模型调用放在扩展进程，MCP 只传无密钥文本与 token 数；预算/用量记在 `design.modelTokens`/job | 若宿主提供 run-scoped 模型用量查询，直接读宿主数据对账 |
| 评估隔离 | 宿主 bash 无 `ops.sandbox` | 插件用 vendored `vendor/puct/sandbox.py` 探测并调用本机 bwrap/sandbox-exec 运行候选；无后端直接拒绝 | 若宿主开放 `ops.sandbox`，候选执行走宿主隔离 |

## 四、阶段 5 每个提交的依赖检查记录

> 每提交收尾按「假设宿主会怎么做 / 绕开了宿主哪个限制 / import 宿主内部模块」三项检查并追加一行。

- **c1 算法插件（`evolve_algorithms/`）**：无新增宿主依赖。仅使用已查证的既有调用（宿主 `ops` 槽位/工具注册与 `ui` 组件白名单未新增名字；算法注册表纯插件内部模块）。`extension.py` 菜单选项沿用既有 `menu` 组件，无新图标/槽位/组件/state 字段。
- **c2 记忆插件核心（`evolve_memory.py` + 挂载）**：无新增宿主依赖。存储在插件自有 `setup_sd.STATE_DIR/evolve-memory`，不调用宿主 memory 接口；仍用 `ops.state` 既有 StateRef（`design` 字段已在 `recovery.py` FIELDS 白名单）。
- **c3 记忆插件界面与工具**：无新增宿主依赖。仅复用既有 webui-tree 组件（`menu`/`action`/`section`/`tag`/`muted`）和 `ops.tool.register`；不 import 宿主内部模块，新增工具在 `SPECS` 白名单内由插件注册。
- **c4 断线续传**：无新增宿主依赖。序号/确认与重连仅在插件 MCP 协议（`runtime_server.py`/`runtime_client.py`）内实现；不依赖宿主新事件或内部模块。
- **c5 丢失扩展展示**：无新增宿主依赖。只修改插件 `programs.py`/`experiment.py`/`extension.py` 的数据透出与渲染，使用既有卡片组件。
