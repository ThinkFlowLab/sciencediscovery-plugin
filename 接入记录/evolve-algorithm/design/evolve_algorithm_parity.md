# Evolve 算法插件 - 能力对照表（阶段 2 / 实施后 + 对齐审计修正）

- **特性性质说明**：SD 原版没有“Evolve 算法插件”这个功能；本特性来源为广实 #2566 新需求。本清单/对照中“原版”部分只盘点 SD 原版与算法相关的既有行为（PUCT/OpenEvolve 硬编码、预算、命令、桌面 UI、测试），作为“现有算法行为不变”的回归基线；统一算法接口、独立模块自行注册、任务指定算法、未知算法明确拒绝和面板已注册算法信息属于新增需求，不在 SD 原版中。

- 原版 SD `3847d728a`；插件基线 `bc1e375`；共 26 项；对齐审计后判断：一致 7、不适用 9、等价 10
- 审计说明：原 parity 在实施后把大量“可直接补齐”机械改成“一致”，并忽略 stub/错误契约/UI 交互/原版测试差异；审计后：内置 PUCT/OpenEvolve 预算/默认值等真一致项保留一致，错误/健康/日志/动态 schema/UI/命令扩展改等价并注明差异，原版读归一化与 stub 语义改不适用，原版测试项改不适用（插件测试为自测，不冒充原版测试）。

| 编号 | 功能点 | 判断（审计后） | 插件现状（源码位置） | 说明 | 宿主接口需求 |
| --- | --- | --- | --- | --- | --- |
| A1 | ENGINES 字典注册 puct、era、openevolve、stub 四个引擎 | 等价 | `engines.py:12` | 原版 ENGINES 含 puct/era/openevolve/stub；插件注册表内置 puct/openevolve 与 era 别名，无 stub（插件无 engine 字段/演示引擎）；算法注册与加载能力对齐，stub 属原版内部演示差异 | — |
| A2 | _ALGORITHMS 白名单为 puct、era、openevolve | 一致 | `engines.py:12` | 无算法白名单/注册表；命令与工具各自硬编码两种算法 | — |
| A3 | 保留 era 作为 PUCT 的历史别名，旧 run 仍可读取 | 一致 | `engines.py:12` | 无 era 别名，旧值加载失败 | — |
| A4 | RunRequest.algorithm 缺省为 puct | 一致 | `experiment.py:428` | preferred_algorithm 缺省返回 puct | — |
| A5 | start_run 拒绝白名单外算法：400 unknown_algorithm 且不启动 run | 等价 | `engines.py:20` | 原版 HTTP 400 unknown_algorithm；插件命令/工具/运行时返回明确本地错误并禁止创建/启动任务；行为结果一致但错误契约/文案不同 | — |
| A6 | start_run 拒绝未知 engine：400 unknown_engine | 不适用 | `engines.py:12` | 插件没有独立 engine 字段，引擎由算法注册项决定，不存在 engine/algorithm 双字段 | — |
| A7 | 健康检查返回可用 engine 列表 | 等价 | `runtime_server.py:130` | 原版 health 返回 engine 列表；插件 engine_status 按算法检查、setup_sd 自检遍历注册算法；不返回同一列表结构 | — |
| A8 | 启动 run 日志记录 engine 与 algorithm | 等价 | `experiment.py:302` | 原版启动日志记录 engine/algorithm；插件在 design/job 记录 algorithm/method，无同格式日志 | — |
| B1 | EvolveAlgorithm 类型限定为 puct 或 openevolve | 等价 | `agent_tools.py:100` | 原版 TS EvolveAlgorithm 类型为 puct|openevolve；插件工具 schema 用动态注册枚举（内置 puct/openevolve）并允许扩展；内置行为一致但类型契约不同 | — |
| B2 | 读路径把未知或 era 归一化为 puct | 不适用 | `experiment.py:424` | 原版 evolveAlgorithm 读路径把未知/era 归一化为 puct；插件 era 通过别名支持，未知算法按 #2566 明确拒绝而非静默回退；不实现 SD 读路径归一化 | — |
| B3 | 按算法区分每次模型调用 token 上限（PUCT 96k，OpenEvolve 128k，关闭思考 16k） | 一致 | `programs.py:40` | EXTENDED puct=96_000、openevolve=128_000，静默 16_000 与原版一致 | — |
| B4 | EVOLVE_THINKING_CEILINGS 按算法列出思考开启上限 | 一致 | `programs.py:80` | programs.budget 用 EXTENDED 或 16_000，按算法区分 | — |
| C1 | /evolve-design 命令解析 --algorithm puct|openevolve 标志 | 等价 | `experiment.py:38` | 原版正则仅接受 --algorithm puct|openevolve；插件接受任意已注册算法名且未知算法明确报错；内置行为一致并扩展新需求，非原文法完全一致 | — |
| C2 | 读取与改写命令中的算法标志且不吞掉任务文本 | 等价 | `experiment.py:38` | 原版解析/改写只支持两种算法；插件动态解析注册名、拒绝未知且不吞任务文本；内置行为一致，扩展算法能力不同 | — |
| C3 | 桌面端命令前导标志解析 --algorithm | 不适用 | — | 插件环境没有 Electron 桌面命令组装层，用户在宿主输入框直接发送文本命令 | — |
| C4 | 桌面端读取命令算法并生成 /evolve-design 命令 | 不适用 | — | 同上，桌面命令辅助函数不在插件环境 | — |
| C5 | evolve-design 技能要求先确认算法（PUCT 或 OpenEvolve）再设计 | 等价 | `prompt_sd.py:74` | 原版 evolve-design 技能要求先确认算法再设计；插件自带 SKILL/STAGES 要求核对目标/评分/算法/预算并支持 --algorithm；文案与流程细节未逐字对齐，仅算法指导能力对应 | — |
| D1 | 创建对话框算法默认 PUCT | 一致 | `experiment.py:428` | 未指定算法时默认 puct | — |
| D2 | 创建对话框提供算法选择芯片及说明卡片（label/tags/bullets） | 等价 | `extension.py:386` | 原版桌面对话框提供算法 chips 及 label/tags/bullets 说明卡；插件用 webui-tree 搜索算法菜单 + 已注册算法信息卡（label/description/单次上限/命令提示），信息覆盖但视觉与交互不等价 | — |
| D3 | 设计对话提示每次调用上限随算法与思考设置变化并写出数值 | 等价 | `extension.py:1643` | 原版 DirectionInput 文案按算法/思考设置写每次调用上限；插件在 Evolve 面板已注册算法信息展示 16k/96k/128k tokens；位置/文案不同，信息一致 | — |
| D4 | 运行详情显示所选算法 | 一致 | `experiment.py:1272` | experiment.algorithm 按算法名显示标签，面板 tag 显示 | — |
| E1 | 原版服务端未知算法拒绝用例 | 不适用 | — | 原版测试针对 FastAPI server（HTTP 400）；插件未运行原版测试；插件 tests/test_evolve_algorithms.py 覆盖对应行为，不冒充原版测试 | — |
| E2 | 原版服务端未知 engine 拒绝用例 | 不适用 | — | 插件无 engine 字段，无对应测试 | — |
| E3 | 原版 schema 命令标志读写用例 | 不适用 | — | 原版 schema 测试针对 TS 命令工具；插件未运行原版测试；插件命令解析测试为插件自测 | — |
| E4 | 原版 schema 预算上限用例 | 不适用 | — | 原版预算上限测试针对 TS 引擎/桌面；插件未运行原版测试；插件预算测试为插件自测 | — |
| E5 | 原版桌面命令算法解析用例 | 不适用 | — | 桌面命令解析不在插件环境，命令解析由 experiment.command 承接（见 C1） | — |
