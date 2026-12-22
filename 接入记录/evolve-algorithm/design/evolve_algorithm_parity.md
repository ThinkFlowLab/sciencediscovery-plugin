# Evolve 算法插件 - 能力对照表（阶段 2 / 实施后）

- 原版 SD `3847d728a`；插件基线 `bc1e375`；共 26 项；已按实施后结果更新：可直接补齐 0（原 14 项已补齐）
- 判断：一致 20、不适用 5、等价 1

| 编号 | 功能点 | 判断（实施后） | 插件现状（源码位置） | 说明 | 宿主接口需求 |
| --- | --- | --- | --- | --- | --- |
| A1 | ENGINES 字典注册 puct、era、openevolve、stub 四个引擎 | 一致（原可直接补齐） | `engines.py:12` | load 只硬编码 puct/openevolve，没有注册表，新增算法需改核心 | — |
| A2 | _ALGORITHMS 白名单为 puct、era、openevolve | 一致（原可直接补齐） | `engines.py:12` | 无算法白名单/注册表；命令与工具各自硬编码两种算法 | — |
| A3 | 保留 era 作为 PUCT 的历史别名，旧 run 仍可读取 | 一致（原可直接补齐） | `engines.py:12` | 无 era 别名，旧值加载失败 | — |
| A4 | RunRequest.algorithm 缺省为 puct | 一致 | `experiment.py:428` | preferred_algorithm 缺省返回 puct | — |
| A5 | start_run 拒绝白名单外算法：400 unknown_algorithm 且不启动 run | 一致（原可直接补齐） | `engines.py:20` | engines.load 抛 ValueError('Unsupported algorithm')；工具/命令/设计不统一拒绝，未知 --algorithm 会被当任务文本 | — |
| A6 | start_run 拒绝未知 engine：400 unknown_engine | 不适用 | `engines.py:12` | 插件没有独立 engine 字段，引擎由算法注册项决定，不存在 engine/algorithm 双字段 | — |
| A7 | 健康检查返回可用 engine 列表 | 一致（原可直接补齐） | `runtime_server.py:130` | engine_status 只按传入算法检查；setup_sd 自检固定两种算法 | — |
| A8 | 启动 run 日志记录 engine 与 algorithm | 一致 | `experiment.py:302` | 实验 job/design 记录 algorithm，状态与回放可核对 | — |
| B1 | EvolveAlgorithm 类型限定为 puct 或 openevolve | 一致（原可直接补齐） | `agent_tools.py:100` | create_evolve_run 参数 schema 硬编码 enum ['puct','openevolve'] | — |
| B2 | 读路径把未知或 era 归一化为 puct | 一致（原可直接补齐） | `experiment.py:424` | 无 era/别名归一化 | — |
| B3 | 按算法区分每次模型调用 token 上限（PUCT 96k，OpenEvolve 128k，关闭思考 16k） | 一致 | `programs.py:40` | EXTENDED puct=96_000、openevolve=128_000，静默 16_000 与原版一致 | — |
| B4 | EVOLVE_THINKING_CEILINGS 按算法列出思考开启上限 | 一致 | `programs.py:80` | programs.budget 用 EXTENDED 或 16_000，按算法区分 | — |
| C1 | /evolve-design 命令解析 --algorithm puct|openevolve 标志 | 一致（原可直接补齐） | `experiment.py:38` | 命令正则只识别 --algorithm puct|openevolve，未知算法不被识别为标志 | — |
| C2 | 读取与改写命令中的算法标志且不吞掉任务文本 | 一致（原可直接补齐） | `experiment.py:38` | 命令解析硬编码两种算法并写死 to lower | — |
| C3 | 桌面端命令前导标志解析 --algorithm | 不适用 | — | 插件环境没有 Electron 桌面命令组装层，用户在宿主输入框直接发送文本命令 | — |
| C4 | 桌面端读取命令算法并生成 /evolve-design 命令 | 不适用 | — | 同上，桌面命令辅助函数不在插件环境 | — |
| C5 | evolve-design 技能要求先确认算法（PUCT 或 OpenEvolve）再设计 | 等价 | `prompt_sd.py:74` | 插件在 STAGES['evolve'] 要求先核对可测目标、基线、评分、算法和预算；算法说明由面板和工具参数给出，不随插件分发原版技能文档 | — |
| D1 | 创建对话框算法默认 PUCT | 一致 | `experiment.py:428` | 未指定算法时默认 puct | — |
| D2 | 创建对话框提供算法选择芯片及说明卡片（label/tags/bullets） | 一致（原可直接补齐） | `extension.py:386` | composer 菜单硬编码 [('puct','PUCT'),('openevolve','OpenEvolve')]；面板只显示当前算法名，无已注册算法说明/参数提示 | — |
| D3 | 设计对话提示每次调用上限随算法与思考设置变化并写出数值 | 一致（原可直接补齐） | `extension.py:1643` | Evolve 面板只显示算法名和检查点，不展示注册算法说明与单次调用上限 | — |
| D4 | 运行详情显示所选算法 | 一致 | `experiment.py:1272` | experiment.algorithm 按算法名显示标签，面板 tag 显示 | — |
| E1 | 原版服务端未知算法拒绝用例 | 一致（原可直接补齐） | — | 原版用例作为插件 c2/c4 测试参照；插件需对未知算法明确拒绝且不创建任务 | — |
| E2 | 原版服务端未知 engine 拒绝用例 | 不适用 | — | 插件无 engine 字段，无对应测试 | — |
| E3 | 原版 schema 命令标志读写用例 | 一致（原可直接补齐） | — | 原版命令标志读写用例作为插件 c2 命令解析测试参照 | — |
| E4 | 原版 schema 预算上限用例 | 一致（原可直接补齐） | — | 原版预算上限用例作为插件 c1/c3 测试参照 | — |
| E5 | 原版桌面命令算法解析用例 | 不适用 | — | 桌面命令解析不在插件环境，命令解析由 experiment.command 承接（见 C1） | — |
