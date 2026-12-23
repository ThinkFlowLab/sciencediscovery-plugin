# 依赖 WorkSwarm 登记（SD 原版完整操作界面）

- 原版 SD：`3847d728a`；插件基线：`bc1e375`；宿主：WorkSwarm `v0.2.11.beta1`

## 要等 WS 的接口需求

| 编号 | SD 功能 | WS 现状（源码） | WS 需提供 | 估计工作量 |
| --- | --- | --- | --- | --- |
| R1 | 阅读器全屏/放大与字号持久化（B4/C6/D1） | 宿主拒绝 fullscreen API（`reader/StructureViewer.tsx:22` 注释）；前端无阅读器字号设置；reader 构建禁用 localStorage | 面板级全屏/放大 API 或允许 iframe fullscreen；应用/会话级阅读器设置（字号）读写接口 | 中 |
| R2 | 完整文件树/编辑器/多标签工作区（A4/A5） | `jiuwenswarm/extensions_v2/webui/constants.py` `SLOT_SPECS` 仅 15 个槽位，无文件树/编辑器/多标签槽位 | 文件树/多标签/编辑器槽位或宿主原生工作区组件嵌入接口 | 大 |
| R3 | 轨迹视图接入插件事件（C2） | `jiuwenswarm/observability/config.py` `trajectory_ui.enabled` 默认 false；系统插件无 trajectory ops/事件 | trajectory 读写/事件注入 ops 与 NDJSON 导出接入 | 中 |

## 可以不等 WS 的绕行

| 类别 | 内容 |
| --- | --- |
| 全屏 | 结构查看器在 `conversation.panel.right` 内用固定定位全屏覆盖（`reader/StructureViewer.tsx:22-40,99-107`），Esc/按钮退出 |
| 多格式预览 | 插件阅读器 `reader/index.tsx` 支持 md/csv/json/py/txt/xlsx/PDB/CIF/SDF/XYZ/.sdresearch，不依赖 SD 桌面文件树 |
| 多会话隔离 | 宿主 `webui.render` 帧按 `session_id`/`slot_id`/`instance_key` 路由，插件状态为 session 级 `StateRef` |

## 每一项卡在哪里

- B4/C6/D1：缺宿主全屏 API 与字号持久化接口，当前只能用面板内放大和默认字号；真机仅验证了放大/退出。
- A4/A5：方案明确不复刻完整 SD 桌面工作台，宿主也无对应槽位；只验证插件右侧阅读器单预览。
- C2：需宿主 trajectory 接口，插件事件目前只在自有回放阅读器展示。

- **R4 研究包可写导入/只读副本（C5）**：插件仅提供导出/只读查看；可写导入、项目选择、只读转副本依赖宿主会话创建/fork/导入 ops（WS-RESUME-01/02）。
