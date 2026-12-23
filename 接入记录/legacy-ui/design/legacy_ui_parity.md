# SD 原版完整操作界面 - 能力对照表（阶段 2 / 实施后 + 对齐审计修正）

- 原版 SD `3847d728a`；插件基线 `bc1e375`；共 19 项；对齐审计后判断：不适用 10、依赖宿主 5、等价 4
- 审计说明：原 parity 将宿主替代界面（主壳/侧栏/composer/设置/记忆/成果对话框）标为“等价”过宽，且将适配后的阅读器组件标为“一致”过严；审计后将非 SD 桌面组件改标不适用，将跨会话研究包导入受限改标依赖宿主并引用 WS-RESUME，将阅读器组件改为等价并注明适配差异/R1。PLG-SLOT-01 等插件专属用例只证明插件/宿主集成契约，不等同 SD 桌面 UI 等价。

| 编号 | 功能点 | 判断（审计后） | 插件现状（源码位置） | 说明 | 宿主接口需求 |
| --- | --- | --- | --- | --- | --- |
| A1 | 桌面应用主壳（App 根组件、会话与侧栏组织） | 不适用 | `package/plugins/research/extension.py` | SD Electron 独立桌面主壳不移植；插件复用 WorkSwarm 宿主会话壳，视觉/布局/完整桌面布局不同，不主张等价 | — |
| A2 | 侧栏会话与项目列表 | 不适用 | `package/plugins/research/extension.py` | SD 桌面侧栏不复刻；宿主提供自己的任务/项目侧栏，插件仅复用，未逐项验证与 SD 侧栏等价 | — |
| A3 | 输入框、队列、附件托盘 | 不适用 | `package/plugins/research/extension.py` | SD 桌面输入框/队列/附件托盘不复刻；复用宿主 native composer，插件只在 input.below 放模式条，不主张等价 | — |
| A4 | 工作区文件树构建与搜索 | 不适用 | `package/plugins/research/extension.py` | 插件环境没有 SD 桌面文件树部件，宿主未开放文件树槽位；预览从「预览」页/工作区文件入口进入 | R2 |
| A5 | 多标签预览状态 | 不适用 | `package/plugins/research/extension.py` | 插件不使用 SD 多标签预览状态，右侧阅读器一次展示一个预览或研究包面板 | R2 |
| A6 | 左右面板可拖拽分栏与宽度 | 不适用 | `package/plugins/research/extension.py` | 面板宽度/分栏由宿主 shell 控制，插件无对应状态 | — |
| B1 | 文档预览类型分发（Markdown/JSON/CSV/代码/HTML/图片/PDF） | 等价 | `reader/index.tsx` | 插件阅读器由原版 apps/desktop/src 构建并适配宿主阅读器容器，包含相同 DocumentPreview 类型分发；离线 Chromium 验证 Markdown/JSON/表格/图片等基本预览；非桌面完整预览容器等价 | — |
| B2 | XLSX 工作簿多 Sheet 渲染与切换 | 等价 | `reader/index.tsx` | 插件阅读器包含原版 WorkbookView，离线 Chromium 验证 XLSX 两 Sheet 切换；宿主阅读器集成非桌面多标签等价 | — |
| B3 | PDB/CIF 等分子结构三维渲染 | 等价 | `reader/StructureViewer.tsx` | 原版 StructureViewer/Mol* 三维渲染被插件阅读器复用并适配宿主（结构查看器改为阅读器内放大，宿主 fullscreen 受限 R1）；PDB/CIF/Mol* 渲染、放大/Esc/恢复已验证，非逐字节源码一致 | — |
| B4 | 阅读字号持久化与全屏/放大控件 | 依赖宿主 | `reader/StructureViewer.tsx` | 宿主拒绝 fullscreen API，结构查看改为阅读器内放大；Markdown 字号控件未接入插件阅读器，缺少可持久化的宿主阅读器设置接口 | R1 |
| B5 | Markdown 渲染与引用芯片 | 等价 | `reader/Report.tsx` | 插件阅读器复用原版 Markdown 渲染组件，离线 Chromium 验证 Markdown 预览与源文切换；引用芯片在宿主成果/报告页面的渲染验证不完整，不主张全量等价 | — |
| C1 | 完整系统设置对话框（模型/搜索/记忆等分组） | 不适用 | `package/plugins/research/extension.py` | SD 完整系统设置对话框不复刻；插件复用宿主设置界面，不主张与 SD 设置页字段/分组等价 | — |
| C2 | 轨迹时间线与事件筛选视图 | 依赖宿主 | `package/plugins/research/extension.py` | 宿主有轨迹 UI，但默认 trajectory_ui.enabled=false 且系统插件无 trajectory ops，插件事件不能进入宿主时间线 | R3 |
| C3 | 科学记忆卡片与溯源对话框 | 不适用 | `package/plugins/research/extension.py` | SD MemoryCardDialog 不复刻；宿主 memory Portal 与插件右侧图谱面板替代，非等价组件 | — |
| C4 | 成果对话框与导出 | 不适用 | `package/plugins/research/extension.py` | SD ArtifactDialog 不复刻；插件用右侧成果面板与宿主预览替代，非等价组件 | — |
| C5 | 研究包导出导入对话框 | 依赖宿主 | `package/plugins/research/artifacts.py` | 研究包导出/只读查看在插件阅读器与面板提供；可写导入、项目选择、只读转副本依赖宿主会话接口（WS-RESUME-01/02），非等价完整对话框 | — |
| C6 | 全屏图标控件 | 依赖宿主 | `reader/StructureViewer.tsx` | 宿主拒绝 fullscreen API，改用阅读器内「放大查看/退出放大」与 Esc 返回 | R1 |
| D1 | 阅读字号常量与默认值 | 依赖宿主 | `reader/StructureViewer.tsx` | reader 构建禁用 localStorage，Markdown 字号持久化未接入；宿主无阅读器字号设置接口 | R1 |
| D2 | 预览快照缓存 | 不适用 | `reader/index.tsx` | 插件阅读器一次打开一个文件、切换即刷新，无 SD 桌面多标签文档缓存；不主张等价 | — |
