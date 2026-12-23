#!/usr/bin/env python3
"""生成 Evolve 能力对照表（MD + JSON），并校验：
  - 清单里每一项都有判断，判断属于五类之一；
  - 没有清单之外的编号；
  - 每项都有插件源码位置（文件与锚点可从插件 worktree 解析出行号）；
  - 等价项写清「原版做法 / 插件做法 / 结果相同」；
  - 不适用项写清「缺失部件」；依赖宿主项写清「需宿主提供」；可直接补齐项写清「差距」。

用法：
  python3 build_parity.py [--worktree <plugin worktree>] [--upstream <original repo>]
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEFAULT_WORKTREE = Path("/home/administrator/workspace/agent/dev/sciencediscovery-plugin-worktrees/evolve")
DEFAULT_UPSTREAM = Path("/home/administrator/workspace/agent/dev/sciencediscovery_github")
PLUGIN = "extensions/science-discovery/package/plugins/research/"
VERDICTS = ("一致", "等价", "可直接补齐", "依赖宿主", "不适用")
VERSIONS = {
    "upstream": "3847d728a",
    "plugin": "bc1e375 (0.9.244)",
    "work_swarm": "v0.2.11.beta1",
}

P = lambda name: PLUGIN + name  # noqa: E731

# id: (verdict, plugin_file_relative_to_worktree, anchor, note)
PARITY = {
    "A1": ("等价", P("experiment.py"), "def command(q, skills):",
           "原版做法：desktop/web 的命令解析器识别 /evolve-design 及 --algorithm/--no-confirm/--allow-direct；插件做法：experiment.command 识别 /evolve-design 与 --algorithm/--no-confirm，--allow-direct 因插件候选执行不支持无隔离模式而不解析；结果相同：标志与目标文本的分离一致，算法与节奏选项均生效，无隔离模式在插件中被禁止。"),
    "A2": ("等价", P("experiment.py"), "def command(q, skills):",
           "原版做法：evolveCommandGoal 去掉前导标志，保留多行目标；插件做法：command 返回去掉 --algorithm/--no-confirm 之后的 body，并保留其余文本；结果相同：目标文本不被标志污染，多行内容进入 objective。"),
    "A3": ("等价", P("experiment.py"), "a = re.match(r\"--algorithm",
           "原版做法：读取 --algorithm 与 --no-confirm 写入算法/节奏；插件做法：command 解析 flags['algorithm']/flags['auto']，create 写入 design.algorithm/auto；结果相同：算法与检查点节奏在手势入口生效。"),
    "A4": ("等价", P("extension.py"), "def checkpoint(d):",
           "原版做法：桌面端解析模型输出中的 evolve-checkpoint 围栏块渲染检查点卡片；插件做法：检查点卡片由插件状态机（design.step/status）渲染为宿主原生按钮与说明，不解析模型围栏块；结果相同：用户看到步骤 1–4 的检查点并按键确认，确认语走 CHECKPOINT 正则。"),
    "A5": ("等价", P("experiment.py"), "CHECKPOINT = re.compile(",
           "原版做法：桌面端识别纯文本检查点标记，已确认步骤不再提示；插件做法：experiment.CHECKPOINT 匹配「确认检查点 N/4，继续」「确认，继续」等确认语，状态机 step 推进后不再展示旧步骤；结果相同：确认按步骤生效、旧检查点不会被重复请求。"),
    "A6": ("不适用", P("extension.py"), "def reply_view(state, request_id, entries=None, audits=None):",
           "缺失部件：插件不接管宿主对模型 Markdown 围栏卡的解析。原因：插件回复由宿主渲染，插件只用固定卡片与按钮表达检查点，不解析模型生成的围栏代码块。"),
    "A7": ("等价", P("experiment.py"), "d[\"auto\"] = True",
           "原版做法：--no-confirm 或 auto 节奏下客户端在检查点卡片后自动续推下一步；插件做法：文本/压缩实验在 d.auto 时由 experiment.message 连续 forward 到运行，程序实验出于代码审阅要求保持逐步确认；结果相同：自动节奏的文本/压缩实验无需多次回复即可进入运行，程序实验仍按检查点确认。"),
    "A8": ("等价", P("extension.py"), "def experiment_progress(state, query):",
           "原版做法：桌面端在缺卡/被拒/等待确认时显示 EvolveStallNotice 提示句；插件做法：experiment_progress 与回复卡按当前 design.status/error/step 生成下一步提示与可点击按钮；结果相同：用户能看出实验停在哪一步、为什么失败以及如何重试。"),
    "A9": ("等价", P("experiment.py"), "TITLES = [",
           "原版做法：四个检查点的卡片规范与确认语（步骤 1–4，最后一步记录启动）；插件做法：experiment.TITLES/describe/CHECKPOINT 实现四步标题、确认按钮和确认语；结果相同：四步顺序、标题与确认语义一致，确认按钮带步骤令牌防止过期授权。"),
    "A10": ("等价", P("resources/skills/evolve-design/SKILL.md"), "# Evolve 实验设计",
            "原版做法：skills/evolve-design/SKILL.md 说明算法、节奏、隔离与四步设计流程；插件做法：resources/skills/evolve-design/SKILL.md 是适配 WorkSwarm 的中文版本，保留检查点、预算、程序确认与工具调用约束；结果相同：模型获得同一套设计流程与限制，入口改为宿主技能加载。"),
    "A11": ("可直接补齐", P("design.py"), "INSTRUCTIONS = \"\"\"You design a reproducible programming experiment.",
            "差距：原版 skills/evolve-design/references/custom-script.md 的分片/结果协议与失败诊断参考文档未随插件包分发，仅在 design.py 指令和 SKILL.md 中概述。计划：随技能补充参考文档（低优先级，不影响 8 条用例主路径）。"),
    "B1": ("等价", P("agent_tools.py"), "\"create_evolve_run\": (",
           "原版做法：create_evolve_run 用 TypeBox 声明 mode/statement/howScored/expansions/workers 等参数与必填项；插件做法：agent_tools.SPECS 声明 statement/algorithm/mode/manifestPath/designProgram/expansions/workers 等参数，invoke 内校验必需目标与互斥字段；结果相同：模型可提交的程序/文本/清单提案字段一致，缺关键字段时返回明确错误。"),
    "B2": ("等价", P("design.py"), "def prepare(s, subject, draft, name, rounds, workers, algorithm, anchor, workflow=None):",
           "原版做法：startProposedRun 把提案落盘、冻结评分卡并计算哈希后启动探针；插件做法：design.prepare/frozen 冻结草案与摘要、programs.card 生成评分卡哈希，runtime_client 提交前校验哈希，再执行 evolve_probe；结果相同：搜索只使用冻结的基线/评估器与评分卡，试跑通过后才进入确认与运行。"),
    "B3": ("等价", P("agent_tools.py"), "本轮已提交，或已有任务在运行",
           "原版做法：同一会话已有运行中的搜索时拒绝第二个提案；插件做法：agent_tools.invoke 检查 d.status 为 running/checking、sid in host.jobs 或本轮已提交则报错；结果相同：会话内同时只有一个 Evolve 任务，重复提交被拒且不消耗预算。"),
    "B4": ("等价", P("programs.py"), "def budget(d):",
           "原版做法：preflight 按算法与 thinking 设置检查每调用 token 下限并提供修正建议；插件做法：programs.budget 计算 maxTokensPerCall/timeout/maxTokens，agent_tools.get_evolve_budget 展示上限与推理模式，forward 校验并行预留；结果相同：预算上限与思考模式下限一致，超额在启动前被拒。"),
    "B5": ("等价", P("programs.py"), "def parallelism(rounds, workers):",
           "原版做法：扩展 1–40、worker 1–8、扩展数须整除并行数且每 worker 至少 4 次；插件做法：programs.parallelism 用相同数值与整除规则校验；结果相同：非法预算在创建、修改与启动阶段均被拒。"),
    "B6": ("等价", P("programs.py"), "def capability():",
           "原版做法：控制面探测 Linux bwrap/macOS Seatbelt/Windows direct 并把能力交给边车；插件做法：programs.capability 调用 vendor detect_local_capability，仅接受 bwrap/seatbelt，否则报错；结果相同：Linux/macOS 使用相同隔离后端；Windows direct 模式在插件中被统一拒绝（更严格）。"),
    "B7": ("可直接补齐", P("programs.py"), "没有可用的隔离执行环境",
            "差距：原版支持 Windows 用户显式确认 --allow-direct/allowUnisolated 后无隔离执行；插件 programs.capability 一律要求 bwrap/seatbelt，未实现该确认路径。计划：后续项（当前 Linux 验收不涉及；涉及安全策略需产品确认）。"),
    "B8": ("可直接补齐", P("programs.py"), "def probe(d, data):",
            "差距：原版 run_probe 对 custom_script/dataset_metric 也执行完整区分度探针（平坦/噪声/余量/不可导入加分/输入篡改/超时/诊断定位）；插件 programs.probe 只做两次基线一致性与损坏候选拒绝，仅 test_gate 路径（gates.py）调用完整 run_probe。计划：后续项，统一 dataset/custom_script 探针入口。"),
    "B9": ("可直接补齐", P("programs.py"), "两次基线结果不一致",
            "差距：同 B8，插件 dataset/custom_script 探针未实现噪声/离散度与饱和/余量拒绝门禁。计划：后续项，复用 sciencediscovery_evolve.probe.run_probe。"),
    "B10": ("可直接补齐", P("programs.py"), "评估器仍接受损坏的候选",
             "差距：插件探针只检查「损坏候选抛异常被接受」，未覆盖不可导入候选被加分、诊断只有裸异常名、输入被篡改等拒绝条件。计划：后续项。"),
    "B11": ("可直接补齐", P("programs.py"), "def probe(d, data):",
             "差距：插件探针未实现输入篡改拒绝与超时配置有效性检查。计划：后续项。"),
    "B12": ("可直接补齐", P("agent_tools.py"), "\"startingPointText\": string(12000),",
             "差距：原版支持 editableFields 与 evolve-input 定向编辑字段（基线 JSON + 可编辑字段选择）；插件 SCHEMA 与设计对话未暴露 editableFields。计划：后续项。"),
    "B13": ("可直接补齐", P("experiment.py"), "def command(q, skills):",
             "差距：原版解析 /evolve-design 末尾 evolve-input JSON 块并校验字段；插件 command 未解析方向块，direction.py 仅作为引擎侧代码存在。计划：后续项。"),
    "B14": ("可直接补齐", P("design.py"), "async def generate(",
             "差距：原版 direction-draft 调模型生成定向搜索 JSON 初稿并校验；插件无草稿生成入口。计划：后续项。"),
    "B15": ("等价", P("programs.py"), "EXTENDED = {\"puct\": 96_000",
             "原版做法：evolve-budget.ts 给出每算法/thinking 的每调用上限与总量换算；插件做法：programs.EXTENDED/budget 给出同样 96k/128k/16k 与 600k/7200s 数值，get_evolve_budget 对外说明；结果相同：内置 PUCT/OpenEvolve 的预算数字与上限一致。"),
    "B16": ("等价", P("assist.py"), "def generation_policy(route, overrides):",
             "原版做法：model-thinking 判定端点能否关闭思考与对应上限；插件做法：assist.generation_policy 通过宿主 reasoning_config/generation capability 给出 thinking/reasoningLevel 与说明；结果相同：无法关闭推理时按开启核算并给出提示。"),
    "B17": ("等价", P("programs.py"), "EXTENDED = {\"puct\": 96_000",
             "原版做法：call-budget 表由 proposal 与 preflight 共用；插件做法：programs.EXTENDED 与 budget() 同时被 create/forward/runtime_client/agent_tools 使用；结果相同：预算展示值与实际启动值同源。"),
    "C1": ("一致", P("sciencediscovery_evolve/scorecard.py"), "def normalize(",
           "插件 scorecard.py 与同提交原版一致，支持 identity/reciprocal/relative_to_baseline/clamp 并统一为大者更优。"),
    "C2": ("一致", P("sciencediscovery_evolve/scorecard.py"), "def normalize(",
           "插件与上游一致：relative_to_baseline 参考固定为基线原始测量，不随当前最优漂移。"),
    "C3": ("一致", P("sciencediscovery_evolve/scorecard.py"), "def aggregate(",
           "插件与上游一致：权重按总和折算，支持 weighted_sum/weighted_geomean。"),
    "C4": ("一致", P("sciencediscovery_evolve/scorecard.py"), "def evaluate_constraints(",
           "插件与上游一致：约束违反单独返回拒绝与 constraint 标识，不改变候选得分。"),
    "C5": ("一致", P("sciencediscovery_evolve/scorecard.py"), "def _clamp(",
           "插件与上游一致：未测量标准不判约束违反，异常数值钳制在合法区间。"),
    "C6": ("等价", P("design.py"), "def validate(obj):",
           "原版做法：TS validateScorecard 校验 criteria/weights/constraints/normalize；插件做法：design.validate 校验草案结构与代码，programs.card 生成并校验 scorecard 结构；结果相同：非法评分卡在运行前被拒，生成后的哈希与运行一致。"),
    "C7": ("一致", P("sciencediscovery_evolve/scorecard.py"), "def score_candidate(",
           "插件 scorecard.py 与上游逐项一致，保持 Python/TS 对照基线。"),
    "C8": ("一致", P("sciencediscovery_evolve/outcome.py"), "def build_outcome(",
           "插件 outcome.py 与上游一致并额外保留 gradingValues 等字段，rawCriteria 不丢失同名 score 原值。"),
    "C9": ("一致", P("sciencediscovery_evolve/outcome.py"), "def normalized_criteria(",
           "插件与上游一致：同一测量在不同 criterion 名称下归一化结果一致。"),
    "D1": ("等价", P("sciencediscovery_evolve/script_domain.py"), "def script_domain(",
           "原版做法：在隔离目录以 runpy 运行评估器，candidate 模块可导入；插件做法：同一 script_domain，新增可选 allowedImports 语法检查（仅在清单声明时启用）；结果相同：正常评估器的导入、分片读取与结果写出一致。"),
    "D2": ("一致", P("sciencediscovery_evolve/script_domain.py"), "def _run_evaluator(",
           "插件与上游一致：只评分 SCIENCE_AGENT_SHARDS 给定分片并读取 SCIENCE_AGENT_RESULT。"),
    "D3": ("等价", P("sciencediscovery_evolve/script_domain.py"), "def _last_result(",
           "原版做法：忽略候选 stdout、评估器崩溃视为运行故障、error 进入下一轮改进提示；插件做法：同样解析结果文件并把异常归为运行故障，但改进提示对 error 做脱敏；结果相同：评分与故障分类一致，仅提示词不携带可能泄露答案的评估器原文（插件加固）。"),
    "D4": ("一致", P("sciencediscovery_evolve/script_domain.py"), "def _diagnosis(",
           "插件与上游一致：无结果/空评估器时返回明确诊断，不记 0 分。"),
    "D5": ("一致", P("sciencediscovery_evolve/shard_roles.py"), "def cases_for(",
           "插件与上游一致：按 seed 的分散槽位映射到用例编号，同槽位稳定。"),
    "D6": ("一致", P("sciencediscovery_evolve/test_gate_domain.py"), "def test_gate_domain(",
           "插件与上游一致并额外在运行后复核冻结文件未被改写，防改测试/删测试。"),
    "D7": ("等价", P("sciencediscovery_evolve/test_gate_domain.py"), "def _read_junit(",
           "原版做法：解析 JUnit XML，failure/error 记为失败，skipped 记为通过；插件做法：同样解析 JUnit，但拒绝 skipped、重复/空用例、DOCTYPE、软链与超大报告并给出明确错误；结果相同：正常完整测试套件的通过率一致；畸形或不完整报告在插件中更严格地拒绝（插件安全策略）。"),
    "D8": ("一致", P("sciencediscovery_evolve/test_gate_domain.py"), "def _roles(",
           "插件与上游一致：rollout/gate/test 用例组按种子划分且互不重叠。"),
    "D9": ("一致", P("sciencediscovery_evolve/measurement.py"), "def supported_metric(",
           "插件与上游一致：支持 mae/rmse/r2/accuracy/seconds 的定义与判定。"),
    "D10": ("一致", P("sciencediscovery_evolve/measurement.py"), "def load_dataset(",
            "插件与上游一致：缺少数据集、缺 gate 分片或指标不支持时拒绝。"),
    "D11": ("一致", P("sciencediscovery_evolve/measurement.py"), "def measure_shards(",
            "插件与上游一致：按行分片测量，NaN 或预测数不符判失败。"),
    "D12": ("一致", P("sciencediscovery_evolve/measurement.py"), "class Measurement:",
            "插件与上游一致：多 criterion 共享数据集执行，rollout/gate 分开测量。"),
    "D13": ("等价", P("datasets.py"), "def settings(",
            "原版做法：API dataset.ts 按种子洗牌并分配 rollout/gate/test 分片；插件做法：datasets.py/programs.split_rules 以同样的种子与分片规则生成 CSV 分片；结果相同：同种子切分稳定、角色不重叠、样本不足拒绝。"),
    "D14": ("等价", P("sciencediscovery_evolve/judge_domain.py"), "def judge_domain(",
            "原版做法：llm_judge 取中位数，离散度超阈值记不可判定；插件做法：同一实现可选 stddev 离散度并限制并发 4（文本提案固定 stddev 0.2）；结果相同：盲评中位数、离散拒绝与不可判定语义一致。"),
    "D15": ("一致", P("sciencediscovery_evolve/judge_domain.py"), "def _first_number(",
            "插件与上游一致：评分回复转数字、越界钳制、空候选不付费、仅展示量表和候选。"),
    "D16": ("一致", P("sciencediscovery_evolve/text_candidate.py"), "def extract_text(",
            "插件与上游一致：提取 fenced/未围栏文本并选择最长块。"),
    "D17": ("依赖宿主", P("programs.py"), "清单无效。请提供 objective、baseline、evaluator",
            "需宿主提供：会话选定的远端 Runner/NPU 作业提交、状态与取消接口（WorkSwarm 插件 ops/RPC 未向系统插件开放 Runner 作业）。插件现状：vendored npu_job.py 存在，但 programs.py 只支持 custom_script/dataset_metric/test_gate，无 npu_job 入口。"),
    "D18": ("依赖宿主", P("programs.py"), "清单无效。请提供 objective、baseline、evaluator",
            "需宿主提供：同 D17，NPU 作业结果解释需要真实 Runner 作业返回与签名请求通道。插件现状：npu_job.interpret_npu_job 代码在包内但不可达。"),
    "D19": ("一致", P("sciencediscovery_evolve/evaluator_support.py"), "def call_with_deadline(",
            "插件与上游一致：带超时空进程调用、只传候选自身副本、记录失败行号。"),
    "D20": ("一致", P("sciencediscovery_evolve/evaluator_support.py"), "def _guard_against_an_orphaned_call(",
            "插件与上游一致：父进程消失时结束孤儿评估器，区分 Windows/Linux。"),
    "E1": ("一致", P("sciencediscovery_evolve/engine.py"), "class RunSpec:",
           "插件 engine.py 与上游一致（仅新增可选 on_import_rejected 回调用于导入检查报告）。"),
    "E2": ("一致", P("sciencediscovery_evolve/puct_engine.py"), "class PuctEngine:",
           "插件 puct_engine.py 与上游同源，主循环、事件与约束处理一致。"),
    "E3": ("一致", P("sciencediscovery_evolve/puct_engine.py"), "def _node(",
           "插件与上游一致：失败候选仍入树，不改变后续 rank 分母。"),
    "E4": ("一致", P("sciencediscovery_evolve/puct_engine.py"), "def on_event(",
           "插件与上游一致：约束违反以 constraint 标识拒绝，非普通失败。"),
    "E5": ("等价", P("sciencediscovery_evolve/puct_engine.py"), "def note_empty(",
           "原版做法：按输出 token 上限与空回复区分原因并记录 empty 节点；插件做法：同一逻辑，原因文案改由引擎 reporter 根据 usage 生成，并附带 reasoning tokens 说明；结果相同：空回复为 invalid 节点、非 0 分，截断原因可读。"),
    "E6": ("一致", P("sciencediscovery_evolve/puct_engine.py"), "def _prior_exponent(",
           "插件与上游一致：cPuct 与 priorExponent 默认行为逐位一致，PROMISE 评分读取沿用。"),
    "E7": ("等价", P("sciencediscovery_evolve/puct_engine.py"), "def _final_held_out(",
           "原版做法：token 预算停止仍做最终 held-out 复评并保留预算停止原因；插件做法：同一逻辑并新增 _merge_domain 在预算停止后完成已提交候选的本地计分；结果相同：预算停止保留已评估候选与复评分数，停止原因不被 max_iters 覆盖。"),
    "E8": ("一致", P("sciencediscovery_evolve/puct_engine.py"), "def _cancellation_reason(",
           "插件与上游一致：用户/墙钟停止不做最终复评，评估中停止记为未评估。"),
    "E9": ("等价", P("sciencediscovery_evolve/puct_engine.py"), "def _stages_rows(",
           "原版做法：多 worker 按批次同步派发、预留访问计数；插件做法：同一批次逻辑，并为 >4 worker 追加 rotate_rollouts 让 4 个 rollout 分片轮转；结果相同：并行批次与节点计数一致，冲突树可选保真度一致。"),
    "E10": ("一致", P("sciencediscovery_evolve/vendor/puct/search.py"), "class PuctStrategy:",
            "插件 vendor PuctStrategy/FlatPuct 与上游一致（仅依赖改为内置 agentdescent）。"),
    "E11": ("一致", P("sciencediscovery_evolve/vendor/puct/tree.py"), "class PuctTree(",
            "插件与上游一致：单节点 rank 0.5、PUCT 公式与绝对 visit 计数。"),
    "E12": ("等价", P("sciencediscovery_evolve/vendor/puct/sandbox.py"), "def detect_local_capability(",
            "原版做法：探测 bwrap/seatbelt/direct 并按后端构建隔离命令；插件做法：同一探测，dataset 模式额外复制 CSV 到 scratch、bwrap 用 unshare-pid 且只读绑定系统目录；结果相同：隔离边界与无后端拒绝一致，数据集真值文件不被候选访问（更严格）。"),
    "E13": ("一致", P("sciencediscovery_evolve/openevolve_engine.py"), "class OpenEvolveEngine:",
            "插件与上游同源（依赖改为内置 agentdescent，保留完整岛屿归档与事件）。"),
    "E14": ("一致", P("sciencediscovery_evolve/openevolve_engine.py"), "def _attempt_depth(",
            "插件与上游一致：depth 沿父链计算，未知父节点为 0。"),
    "E15": ("一致", P("sciencediscovery_evolve/openevolve_engine.py"), "def _mode(",
            "插件与上游一致：单 worker serial、多 worker async、未知模式拒绝。"),
    "E16": ("等价", P("sciencediscovery_evolve/openevolve_engine.py"), "def finish(",
            "原版做法：全失败判 failed、分数全同告警、停止原因写入终态；插件做法：同一逻辑，空回复原因由 reporter 统一生成（含 reasoning tokens）；结果相同：终态、告警与 stopReason 语义一致。"),
    "E17": ("等价", P("sciencediscovery_evolve/vendor/openevolve/search.py"), "class OpenEvolveStrategy:",
            "原版做法：上游 OpenEvolveStrategy 归档/选择/合并与组合指标；插件做法：同一实现，依赖指向内置 agentdescent，并增加不可判定盲评的基线重试/失败处理；结果相同：正常搜索的选择、岛屿迁移与分数映射一致。"),
    "E18": ("一致", P("sciencediscovery_evolve/stub_engine.py"), "class StubEngine:",
            "插件与上游一致：确定性事件序列与拒绝模拟。"),
    "E19": ("等价", P("sciencediscovery_evolve/events.py"), "class EventStream:",
            "原版做法：EventStream 递增 sequence、过滤非有限数、NDJSON 编码；插件做法：同一实现，并按插件精度策略保留原始浮点不再 round 到 6 位（避免极小误差指标变 0）；结果相同：序列号、字段与 JSON 可解析性一致，小指标精度更高。"),
    "E20": ("一致", P("sciencediscovery_evolve/acceptance.py"), "def paired_evidence(",
            "插件与上游一致：paired gate evidence 二项符号检验与 verdict。"),
    "E21": ("一致", P("sciencediscovery_evolve/directed_memory.py"), "class EditMemory:",
            "插件与上游一致：EditMemory 重复编辑/故障计数/回退 visit；入口暴露差距见 B12/B13。"),
    "E22": ("一致", P("sciencediscovery_evolve/direction.py"), "def bound_domain(",
            "插件与上游一致：定向编辑约束仅允许 editable 字段；入口暴露差距见 B12/B13。"),
    "E23": ("等价", P("sciencediscovery_evolve/prompt.py"), "def mutation_prompt(",
            "原版做法：变异提示词携带评分标准、约束、近期历史、失败反馈；插件做法：同一 prompt 实现，script_domain 对失败反馈脱敏、基线契约使用固定接口说明；结果相同：候选改进仍以评分标准、约束和历史为依据，回答不被评估器原文污染（插件加固）。"),
    "E24": ("等价", P("sciencediscovery_evolve/candidates.py"), "class CandidateStore:",
            "原版做法：候选源码按 runId+sha 内容寻址保存与读取；插件做法：同一 CandidateStore，dataset 评估时把 train/test CSV 复制进 scratch 而不是挂载数据目录；结果相同：内容寻址读写一致，数据集真值隔离更强。"),
    "F1": ("等价", P("programs.py"), "EXTENDED = {\"puct\": 96_000",
            "原版做法：evolve-budget.ts 定义每算法 thinking/quiet 调用上限；插件做法：programs.EXTENDED + budget() 与 agent_tools.get_evolve_budget 给出同数值；结果相同：PUCT 96k、OpenEvolve 128k、安静 16k 与扩展上限一致。"),
    "F2": ("可直接补齐", P("programs.py"), "candidate_timeout_seconds=8,",
            "差距：原版固定 EVOLVE_CANDIDATE_TIMEOUT_SECONDS=180 秒、扩展 1–40、worker 1–8、总量 600000、总时长 7200 秒；插件除候选单次评估限时 8 秒（programs/gates/datasets 多处硬编码 8）外其余一致。计划：后续项（改 180 需回归全部评估器测试并确认产品超时策略）。"),
    "F3": ("等价", P("sciencediscovery_evolve/completion.py"), "def completion_for(",
            "原版做法：瞬态 HTTP 重试、断流重试且不重复计费；插件做法：同一 completion，另支持 429 Retry-After 与 reasoning token 统计；结果相同：重试预算、失败归因与用量计费语义一致，429 限流处理更完整。"),
    "F4": ("一致", P("sciencediscovery_evolve/cancellation.py"), "class StopGate:",
            "插件与上游一致：停止原因归一化与 StopGate 传递；插件 Gate 在评估中额外检查用户取消。"),
    "F5": ("一致", P("sciencediscovery_evolve/cancellation.py"), "def stop_allows_finalization(",
            "插件与上游一致：停止后不再请求/评估，预算停止允许收尾复评。"),
    "F6": ("等价", P("sciencediscovery_evolve/outcome.py"), "def raw_measurements(",
           "原版做法：与 completion/proxy 协作统计 droppedExpansions 与原因并写入终态事件；插件做法：引擎侧同一统计字段写入 search_finished，programs.run/experiment.summary/面板透出 droppedExpansions 与 droppedReasons（c5）；结果相同：丢失扩展计数与原始原因可达 UI。"),
    "F7": ("一致", P("sciencediscovery_evolve/provision.py"), "def ensure(",
            "插件与上游一致：依赖包名检查、拒绝可重定向来源参数；插件另以 runtime_env 管理私有 venv/内置环境。"),
    "F8": ("一致", P("sciencediscovery_evolve/sandbox_run.py"), "def run_killable(",
            "插件与上游一致：可中止子进程杀进程树、超时生效。"),
    "F9": ("等价", P("runtime_client.py"), "async def verified_channel(",
            "原版做法：边车 HTTP 环回用 Bearer 内部令牌鉴权；插件做法：MCP stdio 由宿主托管，插件用一次性 48 位 ticket 文件（0600、单次消费、过期）提交运行，并在 verified_channel 校验服务工具与版本；结果相同：只有已授权、版本匹配的当前会话可进入引擎，未授权请求无法直接触达。"),
    "F10": ("一致", P("sciencediscovery_evolve/logging_config.py"), "class _RedactingFormatter(logging.Formatter):",
            "插件与上游一致：日志中凭证与 Authorization 脱敏。"),
    "G1": ("等价", P("runtime_server.py"), "async def engine_status(",
            "原版做法：GET /health 无鉴权返回状态与运行中数量；插件做法：MCP 工具 engine_status 按算法加载引擎并返回 version/ready，setup_sd.check_tools 调用自检；结果相同：宿主和插件能在提交前确认引擎就绪与版本。"),
    "G2": ("等价", P("runtime_server.py"), "async def task_step(",
            "原版做法：POST /runs 以连接为存活信号流式返回 NDJSON 事件；插件做法：evolve_run 领取单次 ticket 启动任务，扩展通过 task_step 轮询 progress 并转发模型请求；结果相同：事件按序进入设计进度与回放，连接断开即停止模型请求。"),
    "G3": ("等价", P("runtime_server.py"), "async def task_step(",
           "原版做法：事件带 sequence，可用 resume_from_sequence 续传不丢不重；插件做法：task_step 为每条进度分配 seq 并支持 since 回放，完成的任务在短期内缓存结果与事件，runtime_client 重连后用 since 水位线去重续传（c4）；结果相同：断线恢复后候选与曲线补齐且不重复。"),
    "G4": ("等价", P("runtime_server.py"), "async def engine_status(",
            "原版做法：未知算法/引擎名返回 400；插件做法：engines.load 对未知算法抛 ValueError，engine_status 与 runtime_client 校验 algorithm 一致才运行；结果相同：未知算法不能启动（更明确的报错由 ALG 开发补齐）。"),
    "G5": ("等价", P("agent_tools.py"), "if name == \"stop_evolve_run\":",
            "原版做法：POST /runs/{id}/stop 支持原因/理由，未知 search 不算错误，裸请求视为用户停止；插件做法：stop_evolve_run 校验用户明确要求与 runId，再 cancel design 并向任务发送 cancel；结果相同：停止立即生效、终态保留已评估进度。"),
    "G6": ("等价", P("runtime_server.py"), "await asyncio.wait_for(run.pulse.wait(), 0.32)",
            "原版做法：静默流每 15 秒空行心跳防代理超时；插件做法：task_step 最长等待 0.32 秒即返回 running/pending 状态或模型请求，由扩展立即响应；结果相同：长时间模型调用期间连接保持活跃且不产生伪事件。"),
    "G7": ("等价", P("runtime_client.py"), "raise programs.SearchDisconnected(",
           "原版做法：客户端断开即停止边车运行并清 in-flight，客户端重连时续传；插件做法：连接断开后按固定次数与间隔重连同一 job，重连耗尽才标记 SearchDisconnected 并尝试取消任务（c4）；结果相同：断线后能恢复且不丢事件，最终失败有明确中断提示。"),
    "G8": ("等价", P("runtime_server.py"), "if len(jobs) >= 6:",
            "原版做法：同 search_id 飞行中重复提交被拒，引擎异常以 failed 终态收尾；插件做法：会话层拒绝重复提交、runtime_server 限制并发任务数并清理完成 job，异常映射 failed/运行错误；结果相同：不会并行重复搜索，失败有终态。"),
    "G9": ("等价", P("recovery.py"), "data[\"branches\"][i] = dict(data[\"branches\"][i], study_error=\"上次研究中断。可从最近的研究检查点继续。\")",
            "原版做法：边车启动时结算上次进程遗留的孤儿 Idea research 并回填摘要；插件做法：恢复会话状态时 recovery.clean 把运行中的研究标为中断并提示可继续；结果相同：重启后孤儿研究不会保持运行中，可继续且有说明。"),
    "G10": ("等价", P("runtime_client.py"), "async def model_answer(",
            "原版做法：运行请求携带 run 级代理令牌，服务商密钥只在控制面；插件做法：模型调用由扩展通过宿主模型工厂发起，MCP 只收到不含密钥的模型回复与 token 数；结果相同：边车/MCP 进程从未持有服务商凭证。"),
    "H1": ("等价", P("extension.py"), "async def launch(self, ops, d):",
            "原版做法：orchestrator 管理运行生命周期、事件落盘、订阅与终态；插件做法：extension.launch 在宿主扩展进程执行搜索，experiment.record_progress/save 写入会话状态并触发重绘，异常收敛为 failed/cancelled；结果相同：运行可追踪、进度持久化、终态与成果一致。"),
    "H2": ("等价", P("recovery.py"), "def clean(state):",
            "原版做法：events.ndjson 为真源，watermark 幂等重放；插件做法：宿主 StateRef 版本化保存 design.progress/job，冲突时重读重试，recovery.clean 只恢复白名单字段；结果相同：刷新/重启后进度可恢复且不会重复执行。"),
    "H3": ("等价", P("experiment.py"), "def lookup_run(state, rid=None, *, current_branch=False):",
            "原版做法：store 持久化 run 列表并按会话过滤；插件做法：会话状态 experiments/sd_history 保留最近运行，lookup_run 按分支与回执校验读取；结果相同：查询本会话/分支的历史实验并返回摘要。"),
    "H4": ("等价", P("runtime_client.py"), "async def run_job(kind, payload, model, emit, stop):",
            "原版做法：sidecar 解析跨块 NDJSON、跳过坏行与心跳；插件做法：runtime_client 通过 MCP 结构化 progress 列表接收记录，MCP/websocket 层处理分帧；结果相同：事件记录完整有序进入设计状态。"),
    "H5": ("等价", P("extension.py"), "async def repaint(self, ops, d):",
            "原版做法：HTTP 路由以 SSE 推送事件、JSON 回放历史；插件做法：扩展在每次进度/状态变化时调用 ops.ui.render 重绘受影响槽位，刷新时从状态重放；结果相同：界面实时更新且刷新后显示一致。"),
    "H6": ("等价", P("agent_tools.py"), "def session_lookup(ops, name, args):",
            "原版做法：HTTP 路由按会话列 run、按 id 读候选并拒绝路径穿越；插件做法：session_lookup/lookup_run 限定当前会话与分支，ID 用 32 位十六进制或 jobId 校验，候选经历史/版本回执核对；结果相同：查询受会话作用域约束、非法 ID 返回未找到。"),
    "H7": ("等价", P("agent_tools.py"), "if name == \"stop_evolve_run\":",
            "原版做法：stop-run 校验会话作用域，终态直接返回，未知 id 列出本会话 run；插件做法：stop_evolve_run 校验当前会话 runId 精确匹配，终态返回 summary，未知返回 not_found；结果相同：只能停止本会话当前实验，重复停止安全。"),
    "H8": ("等价", P("experiment.py"), "def can_retry(d):",
            "原版做法：retry 由持久化 goal 重建 run，拒绝非失败/会话忙/未知 run；插件做法：can_retry/message 在 failed/cancelled 后接受「重试/重新运行」，保留目标/算法/清单或文本设置并重新走检查点；结果相同：失败卡可重试且已保存目标不丢失。"),
    "H9": ("等价", P("extension.py"), "interruption=isinstance(exc, experiment.programs.SearchDisconnected)",
            "原版做法：流无终端事件记失败，记录无法持久化则停止搜索；插件做法：launch 捕获异常写入 failed/interruption，写入冲突重试三次后放弃并记日志；结果相同：异常不会静默成功，状态与原因可见。"),
    "H10": ("等价", P("assist.py"), "def configured_model(",
            "原版做法：run-scoped 代理令牌只能发起该 run 的补全，结束即撤销；插件做法：扩展直接用宿主模型工厂为本次任务创建模型对象，随任务结束销毁；结果相同：模型调用只服务于该次搜索，凭证不落地到 MCP。"),
    "H11": ("等价", P("runtime_client.py"), "async def model_answer(",
            "原版做法：代理透传用量（未知不记 0）、429 转发重试延迟；插件做法：model_answer 读取 usage_metadata.total_tokens，非正/未知记 None，model_failure 给出 429 等错误说明；结果相同：用量未知与 0 区分、失败有明确提示（插件侧不自动重试 429，由用户重试）。"),
    "H12": ("依赖宿主", P("agent_tools.py"), "async def run_shell(",
            "需宿主提供：会话选定 Runner 的 NPU 作业提交/状态/取消与权限 epoch 接口（系统插件只有 ops.tool.check/call 与前台 bash）。插件现状：Evolve 只走本地项目评估器，无 NPU 作业通道。"),
    "H13": ("依赖宿主", P("extension.py"), "def register(self, registrar):",
            "需宿主提供：会话/项目删除事件或查询接口，以便插件停止运行中的搜索。插件现状：扩展未注册删除相关事件；任务随宿主取消/超时收尾，无主动结算保证。"),
    "H14": ("等价", P("evidence.py"), "def reproduction(state, v):",
            "原版做法：研究包导出/导入 run 记录与事件并校验字段；插件做法：evidence.reproduction/archive 导出成果版本、运行记录、候选与复算清单，导入走恢复的状态白名单与摘要校验；结果相同：研究包携带可复算的 Evolve 记录且在导入侧不视为存活运行。"),
    "H15": ("等价", P("memory.py"), "def project(state):",
            "原版做法：控制面异步把 run 事件镜像进科学记忆图，失败不影响搜索；插件做法：memory.project 从会话快照按需生成本地属性图（含实验版本与运行节点），失败只影响图谱展示；结果相同：图谱包含实验/运行/输入关系，搜索不受图谱影响。"),
    "H16": ("等价", P("setup_sd.py"), "async def ready_server(rpc, name, provision=False):",
            "原版做法：availability 未初始化时拒绝操作，显式 Init 并发等待并健康/认证探测；插件做法：setup_sd 自检/ready_server、runtime_env 准备私有环境、engines.diagnosis 给出缺失模块修复提示；结果相同：未就绪时拦截并提示，修复/自检后可提交任务。"),
    "H17": ("等价", P("extension.py"), "def saved_source(state, ref):",
            "原版做法：按 runId+hash 读候选源并拒绝非法 hash/穿越；插件做法：候选源码保存在版本 judgment/export_drafts 中，saved_source 校验版本、作业与 SHA 后才返回；结果相同：只有摘要匹配的历史候选可见，非法引用返回空。"),
    "H18": ("等价", P("recovery.py"), "def clean(state):",
            "原版做法：研究包恢复的 run 永不视为本机存活搜索；插件做法：导入只恢复白名单中的版本/实验记录，运行中状态在 clean 中转 failed 中断；结果相同：导入的记录不会显示为本机正在运行的任务。"),
    "H19": ("等价", P("experiment.py"), "STATUS = {",
            "原版做法：EvolveRunStatus/失败码区分为服务重启/断连/不可用/搜索失败；插件做法：design.status + error 文本 + interruption 标记区分失败、取消、中断与断连；结果相同：用户能看到不同失败原因并决定重试或检查服务。"),
    "I1": ("等价", P("extension.py"), "def composer_controls(state):",
            "原版做法：会话内 Evolve 运行卡片显示名称、耗时、状态、失败原因与重试；插件做法：composer_controls 在输入框下方显示模式/状态/停止/重试入口，检查点卡显示目标与步骤，实验历史列出已完成项；结果相同：会话内可见当前状态并操作重试/停止/看板。"),
    "I2": ("等价", P("extension.py"), "if page == \"evolve\":",
            "原版做法：全屏任务面板含总览、分数曲线、树、预算与停止按钮；插件做法：右侧笔记本页签展示实验进展/候选、比较卡、历史，回放阅读器（reader/Replay.tsx）提供分数曲线、树/节点列表与候选源码；结果相同：用户能查看总览、分数与树并停止运行。"),
    "I3": ("等价", P("extension.py"), "DELIVERY_LABELS",
            "原版做法：卡片状态标签与不可用 sidecar 独立翻译；插件做法：experiment.STATUS/DELIVERY_LABELS 与 graph_unavailable/自检错误给出状态与可操作原因；结果相同：状态与不可用原因清晰可读。"),
    "I4": ("等价", P("experiment.py"), "def record_progress(d, record):",
            "原版做法：事件归约成候选视图、水位线幂等、失败候选不获选、四判定区分；插件做法：record_progress 将引擎进度按 index 记录到 progress，重复/未计分候选由引擎与 lab.repeated_programs 标注，winner 只来自引擎；结果相同：候选列表、得分与判定与引擎事件一致，失败候选不获选。"),
    "I5": ("等价", P("programs.py"), "chosen = end.get(\"bestNodeIndex\")",
            "原版做法：头条分数优先 gate、未获胜回退基线、失败候选不头条；插件做法：programs.run 用 engine 的 bestNodeIndex，扩展比较卡展示测试分片基线与优选值，未获选时按基线胜出处理；结果相同：展示的优选/基线值来自实测结果且不会选失败候选。"),
    "I6": ("等价", P("experiment.py"), "def search_summary(job):",
           "原版做法：丢失扩展时显示数量/原因且全丢时不声称分数；插件做法：programs.run 透出 droppedExpansions/droppedReasons，experiment.summary 带出，Evolve 面板显示丢失数量与原因（c5）；结果相同：用户看到丢失统计与原因，全部丢失时保持失败状态不声称分数。"),
    "I7": ("等价", P("version_diff.py"), "def changes(before, after):",
            "原版做法：桌面/网页 text-diff 用 LCS 生成插入/删除/替换行并折叠上下文；插件做法：version_diff.py 实现同样的行级 LCS 与上下文折叠，CandidateInspector 展示源码变更；结果相同：Diff 的增删改与折叠行为一致。"),
    "I8": ("等价", "extensions/science-discovery/reader/Replay.tsx", "ScoreChart",
            "原版做法：分数图表分开 rollout/gate/test 三条测量线；插件做法：Replay.tsx 使用 ScoreChart 展示候选得分演进与选择，节点列表显示复评/测试值，比较卡展示测试分片；结果相同：用户能区分搜索得分与最终验证值（插件以列表/比较卡补充 test 线）。"),
    "I9": ("等价", P("extension.py"), "复评 · 归一化得分",
            "原版做法：候选流显示四类结果、取消候选既非接受也非失败、违反约束单列；插件做法：进展卡按候选列出得分、未计分/重复/导入拒绝原因，取消状态保留已评估候选；结果相同：用户能分辨成功、拒绝、失败与未评估候选。"),
    "I10": ("等价", "extensions/science-discovery/reader/Replay.tsx", "CandidateInspector",
            "原版做法：候选详情展示 Diff、失败原因、拦截候选不展示、约束违反不当普通失败；插件做法：CandidateInspector 展示父候选对比与源码变更，违规/导入拒绝在候选列表说明，未计分候选折叠列出；结果相同：候选详情可读且分类清晰。"),
    "I11": ("等价", "extensions/science-discovery/reader/Replay.tsx", "EvolveTree",
            "原版做法：搜索图按深度/兄弟序布局并增量补丁；插件做法：Replay 的 EvolveTree 组件按父子关系绘制可拖动/缩放/选择的搜索树，选择候选联动详情；结果相同：用户能浏览搜索树并选中候选。"),
    "I12": ("等价", "extensions/science-discovery/reader/Replay.tsx", "EvolveNodeList",
            "原版做法：搜索图表格展示所有通道并按判定本地化；插件做法：EvolveNodeList 列出候选、得分、来源与选中态，侧栏提供指标与对比；结果相同：表格化查看候选信息且不暴露引擎内部枚举名。"),
    "I13": ("等价", "extensions/science-discovery/reader/Replay.tsx", "EvolveNodeList",
            "原版做法：OpenEvolve 岛屿在网格视图分带显示；插件做法：OpenEvolve 结果同样进入 Replay 的节点列表/树与得分曲线，但无独立岛屿网格；结果相同：候选、分数与归档结果均可查（岛屿分带仅为视觉呈现，插件未复刻）。"),
    "I14": ("等价", P("extension.py"), "新候选 {count} / {d['rounds']}",
            "原版做法：预算条按已用 token/请求与上限封顶显示；插件做法：进展卡显示「新候选 n / rounds」「已尝试 attempts / rounds」与模型请求/服务报告 token，确认卡显示每调用上限与总预算；结果相同：用户能看到预算使用与上限。"),
    "I15": ("等价", P("extension.py"), "if key == \"ed_algorithm\" and isinstance(value, str) and algorithms.is_registered(value):",
            "原版做法：算法选择器可选 PUCT/OpenEvolve 并与 --algorithm 标志同步；插件做法：ed_algorithm 菜单切换 state/design.algorithm，命令 --algorithm 支持同样选择；结果相同：任务可指定两种算法之一；扩展多算法由 ALG 开发统一注册表。"),
    "I16": ("等价", P("runtime_client.py"), "def numerical_status():",
            "原版做法：EvolveSetup 未就绪/初始化中禁用操作，显式 Init 报告进度并允许失败重试；插件做法：setup_sd 自检与 runtime_client.numerical_status/prepare_numerical 自动准备数值环境并报告进度/错误，失败可重新自检重试；结果相同：未就绪时不能提交，初始化可重试且报错可读。"),
    "I17": ("等价", P("extension.py"), "async def repaint(self, ops, d):",
            "原版做法：活跃卡片定时轮询、终态停止、卸载清理定时器；插件做法：搜索进度变化时扩展主动 save+repaint，终态后不再重绘，宿主会话卸载后无客户端定时器；结果相同：活跃期界面更新、终态后停止、无泄漏定时器。"),
    "I18": ("等价", P("extension.py"), "def experiment_heading(d):",
            "原版做法：长目标取首句或截断加省略号并去掉「任务：」标签；插件做法：experiment_heading 按长度截断目标（110/180 字）并保留研究节点假设；结果相同：长目标在卡片中截断可读且可从详情查看完整目标。"),
    "I19": ("等价", P("runtime_client.py"), "raise programs.SearchDisconnected(",
            "原版做法：桌面断流最多重连 3 次、间隔 2 秒并续传事件；插件做法：runtime_client 在连接异常时最多重连 3 次、默认间隔 2 秒，用 seq 水位线续传并去重（c4）；结果相同：断流后自动恢复，候选和曲线不丢不重。"),
    "I20": ("等价", P("extension.py"), "async def render_targets(self, ops, targets):",
            "原版做法：桌面运行轮询处理恢复/失败容忍/会话切换/隐藏窗口暂停；插件做法：会话状态按 session 隔离，宿主负责页面可见性与渲染调度，扩展只响应事件并重绘目标槽位；结果相同：切换会话不串状态，刷新/重开可恢复进度。"),
    "I21": ("可直接补齐", P("extension.py"), "if key == \"ed_algorithm\" and isinstance(value, str) and algorithms.is_registered(value):",
             "差距：原版 DirectionDialog/FieldDirection 选择可编辑字段并生成定向基线；插件面板无定向输入入口。计划：后续项（与 B12–B14 一致）。"),
    "I22": ("等价", P("search_service.py"), "def replay(run):",
            "原版做法：运行可从事件序列回放候选与分数；插件做法：search_service.replay 把历史 job 转为回放数据结构，extension 以 @experiment/@replay 在阅读器展示可回放树、曲线与候选源码；结果相同：完成/中止实验均可回放查看。"),
    "J1": ("依赖宿主", P("extension.py"), "def register(self, registrar):",
            "需宿主提供：trajectory ops/事件或读取接口，使插件能读取会话历史账本并注入自己的视图（当前系统插件只有 turn.*/tool.* 实时事件）。插件现状：无轨迹账本实现。"),
    "J2": ("依赖宿主", P("agent_tools.py"), "SPECS = {",
            "需宿主提供：轨迹请求窗口/分页/压缩标记与重试标记的数据面（trajectory.* 10 个 RPC 存在但未向系统插件开放）。插件现状：插件只能监听实时工具/轮次事件，不能读取历史轨迹。"),
    "J3": ("依赖宿主", P("agent_tools.py"), "SPECS = {",
            "需宿主提供：子 Agent 谱系与运行归属数据（trajectory subjects/sequences），插件无接口查询。插件现状：未实现子 Agent 轨迹分组。"),
    "J4": ("依赖宿主", P("agent_tools.py"), "SPECS = {",
            "需宿主提供：轨迹搜索所需的历史记录读取接口；插件现状：插件只能搜索当前会话状态中的版本/证据，不提供轨迹搜索。"),
    "J5": ("依赖宿主", P("agent_tools.py"), "SPECS = {",
            "需宿主提供：轨迹时间轴数据（各记录时间戳与区间）；插件现状：未实现时间轴视图。"),
    "J6": ("依赖宿主", P("extension.py"), "def register(self, registrar):",
            "需宿主提供：轨迹视图/渲染槽位或轨迹数据读取接口；插件现状：WorkSwarm 轨迹 UI 默认关闭且无插件 trajectory ops，插件不能把 Evolve/Idea Tree 事件写入 Session 轨迹。"),
    "J7": ("依赖宿主", P("extension.py"), "def register(self, registrar):",
            "需宿主提供：同 J6，实时/历史轨迹事件与筛选接口；插件现状：仅能用自己的回放阅读器查看 Evolve 记录。"),
    "J8": ("依赖宿主", P("extension.py"), "export_sd",
            "需宿主提供：会话轨迹 NDJSON 导出接口或导出事件接入；插件现状：插件提供成果/研究包导出（export_sd）和 Evolve 回放，但不导出宿主会话轨迹 NDJSON。"),
    "J9": ("依赖宿主", P("extension.py"), "export_sd",
            "需宿主提供：同 J8，文件保存对话框/流式导出通道；插件现状：只有插件自有导出页面与下载，无会话轨迹导出。"),
    "J10": ("依赖宿主", P("agent_tools.py"), "SPECS = {",
            "需宿主提供：轨迹查询 API 的插件访问方式；插件现状：无 trajectory 工具/ops。"),
    "K1": ("依赖宿主", P("extension.py"), "def usage_guide(mode):",
            "需宿主提供：逐轮 run usage 明细接口（runId、输入/输出/缓存 token）；插件现状：只能通过 ops.session.usage 获取当前上下文估算与监听 context.usage.updated，无法读取历史逐轮用量做对账。"),
    "K2": ("依赖宿主", P("extension.py"), "def usage_guide(mode):",
            "需宿主提供：用量字段完整性/未知与 0 区分的数据契约；插件现状：插件侧无用量数据面，无法呈现部分报告。"),
    "K3": ("依赖宿主", P("extension.py"), "def usage_guide(mode):",
            "需宿主提供：消息级用量展示槽位或接口；插件现状：插件只在实验摘要里有自己的 modelTokens/usageKnown，不接管宿主单轮用量展示。"),
    "K4": ("依赖宿主", P("extension.py"), "def usage_guide(mode):",
            "需宿主提供：会话切换/重渲染时的用量缓存与失效管理；插件现状：无相关代码，仅有宿主状态版本化机制。"),
    "K5": ("依赖宿主", P("extension.py"), "def usage_guide(mode):",
            "需宿主提供：用量失败重试与上次数据保留的数据面；插件现状：无用量请求逻辑。"),
    "K6": ("不适用", P("extension.py"), "def view(slot, state, image_url=None, files=None, preview=None):",
            "缺失部件：插件没有独立的用量设置页；该页面由 WorkSwarm 宿主设置页承接，插件不复刻。原因：方案约定模型与用量复用宿主界面。"),
    "K7": ("不适用", P("extension.py"), "def view(slot, state, image_url=None, files=None, preview=None):",
            "缺失部件：插件没有独立的用量设置页/模型用量表；由宿主设置页承接。原因：避免与宿主重复实现。"),
    "K8": ("不适用", P("extension.py"), "def view(slot, state, image_url=None, files=None, preview=None):",
            "缺失部件：插件没有用量统计图表组件；由宿主用量页承接。原因：模型与用量复用宿主界面。"),
    "K9": ("不适用", P("extension.py"), "def view(slot, state, image_url=None, files=None, preview=None):",
            "缺失部件：插件无独立用量页与 API 客户端；由宿主用量页承接。原因：同上。"),
    "K10": ("不适用", P("extension.py"), "def view(slot, state, image_url=None, files=None, preview=None):",
            "缺失部件：插件无独立用量页格式化/快捷范围组件；由宿主用量页承接。原因：同上。"),
    "L1": ("等价", P("runtime_client.py"), "def numerical_status():",
            "原版做法：launcher EvolveRuntime 状态机 not_initialized/installing/ready/error；插件做法：runtime_client.numerical_status/prepare_numerical 与 setup_sd 自检报告环境准备/已就绪/失败原因，缺失组件时拦截提交并给修复提示；结果相同：用户看到未就绪原因，修复后能提交小预算任务。"),
    "L2": ("等价", P("runtime_env.py"), "def inventory():",
            "原版做法：evolve-install 校验发布版本与冻结运行时锁/校验和；插件做法：runtime_env 校验离线 index SHA(BUNDLE)、各 runtime zip SHA、文件数与平台，runtime-requirements lock 哈希决定环境目录；结果相同：被篡改或不匹配的环境不会启用。"),
    "L3": ("等价", P("runtime_env.py"), "def prepare_bundle(root):",
            "原版做法：截断/超限/HTTP 错误/校验不符不提升并允许重试；插件做法：unpack 在临时目录校验每个 zip/SHA/条目后原子 rename 到正式目录，失败清理暂存并返回可重试错误；结果相同：失败不会留下半成品环境。"),
    "L4": ("等价", P("runtime_env.py"), "def install_lock(root):",
            "原版做法：并发下恢复每安装私有令牌、拒绝软链/托管目录、无网络；插件做法：install_lock 串行化准备，目录 0700、拒绝软链路径，内置环境准备不联网；结果相同：并发准备安全、权限私有、离线可完成。"),
    "L5": ("等价", P("runtime_env.py"), "def unpack(index, target):",
            "原版做法：归档解包仅接受正规 Evolve 源文件，拒绝穿越/绝对路径/反斜杠/链接/特殊文件/超限；插件做法：unpack 校验 max 大小/条目数、external_attr==0o100644、路径分量非空/非./..、无反斜杠或冒号；结果相同：危险条目被拒绝，只写常规文件。"),
    "L6": ("等价", P("runtime_env.py"), "LOCK = HERE / \"runtime-requirements.txt\"",
            "原版做法：冻结依赖清单 EVOLVE_REQUIREMENTS 与锁导出一致；插件做法：runtime-requirements.txt 与 offline-wheels.json 随包构建，runtime_env 以两文件内容哈希目录并离线安装；结果相同：依赖版本由包锁定、离线可复现。"),
    "L7": ("等价", P("runtime_client.py"), "async def prepare_numerical():",
            "原版做法：启动/认证/健康检查超时与失败可重试，意外退出清端点；插件做法：prepare_numerical/runtime_env.works 自检导入与依赖，setup_sd.ready_server 健康检查，失败由 runtime_env.explain 给出修复提示并可重新自检；结果相同：失败可诊断、修复后可恢复。"),
    "L8": ("等价", P("runtime_env.py"), "def prepare_bundle(root):",
            "原版做法：关闭期间初始化不发布迟到安装；插件做法：环境解压在临时目录完成后原子切换，进程中断不会替换已验证目录（.verified 标记）；结果相同：不会发布不完整环境。"),
    "L9": ("等价", P("runtime_env.py"), "def run(cmd, limit=30):",
            "原版做法：受管边车只接收候选/日志设置与源码预置设置，不继承模型凭证；插件做法：runtime_env.run 只保留 HOME/PATH/代理/TLS 等白名单环境变量并设 PIP_CONFIG_FILE=/dev/null，sdresearch MCP 配置 env={}；结果相同：模型凭证不会传给评估器/子进程。"),
    "L10": ("不适用", P("runtime_client.py"), "async def transport(kind, payload):",
             "缺失部件：插件没有独立 launcher 控制面和自有边车子进程，搜索运行在 WorkSwarm 托管的 MCP 进程中。原因：插件化方案把进程生命周期交给宿主。"),
    "L11": ("不适用", P("runtime_client.py"), "async def transport(kind, payload):",
             "缺失部件：插件无源码/容器栈 CLI 桥接部件；运行进程由 WorkSwarm 宿主管理。原因：同上。"),
}


def resolve(worktree: Path, rel: str, anchor: str) -> tuple[int, str]:
    path = worktree / rel
    if not path.is_file():
        raise SystemExit(f"plugin file missing: {rel}")
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    for i, line in enumerate(lines, 1):
        if anchor in line:
            return i, line.strip()[:140]
    raise SystemExit(f"plugin anchor not found in {rel}: {anchor!r}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--worktree", type=Path, default=DEFAULT_WORKTREE)
    ap.add_argument("--upstream", type=Path, default=DEFAULT_UPSTREAM)
    args = ap.parse_args()
    features = json.loads((HERE / "evolve_features.json").read_text(encoding="utf-8"))
    ids = [item["id"] for item in features["items"]]
    errors: list[str] = []
    if set(PARITY) - set(ids):
        errors.append("对照表含清单外编号: " + ", ".join(sorted(set(PARITY) - set(ids))))
    missing = [i for i in ids if i not in PARITY]
    if missing:
        errors.append("清单项未判断: " + ", ".join(missing))
    rows = []
    counts = {v: 0 for v in VERDICTS}
    for item in features["items"]:
        entry = PARITY.get(item["id"])
        if entry is None:
            continue
        verdict, rel, anchor, note = entry
        if verdict not in VERDICTS:
            errors.append(f"{item['id']} 非法判断 {verdict}")
            continue
        counts[verdict] += 1
        if verdict == "等价" and not all(k in note for k in ("原版做法：", "插件做法：", "结果相同：")):
            errors.append(f"{item['id']} 等价说明缺三句")
        if verdict == "不适用" and "缺失部件：" not in note:
            errors.append(f"{item['id']} 不适用缺缺失部件")
        if verdict == "依赖宿主" and "需宿主提供：" not in note:
            errors.append(f"{item['id']} 依赖宿主缺接口需求")
        if verdict == "可直接补齐" and "差距：" not in note:
            errors.append(f"{item['id']} 可直接补齐缺差距说明")
        try:
            line, text = resolve(args.worktree, rel, anchor)
        except SystemExit as exc:
            errors.append(f"{item['id']} {exc}")
            line, text = 0, ""
        rows.append({**item, "verdict": verdict, "plugin": {"file": rel, "line": line, "anchor": anchor, "line_text": text}, "note": note})
    if errors:
        print(f"{len(errors)} errors:", file=sys.stderr)
        for e in errors:
            print("  " + e, file=sys.stderr)
        return 1
    assert sum(counts.values()) == len(rows) == len(ids)
    out = {
        "versions": VERSIONS,
        "total": len(rows),
        "counts": counts,
        "items": rows,
    }
    (HERE / "evolve_parity.json").write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    lines = [
        "# Evolve 能力对照表",
        "",
        f"- 原版 SD：`{VERSIONS['upstream']}`；插件：`{VERSIONS['plugin']}`；宿主：`{VERSIONS['work_swarm']}`",
        f"- 共 {len(rows)} 项；判断统计：" + "、".join(f"{k} {v}" for k, v in counts.items()),
        "- 由 `design/build_parity.py` 生成，插件行号从 worktree 源码锚点解析。",
        "",
        "## 一、总表",
        "",
        "| 编号 | 原版功能 | 判断 | 插件出处 | 说明 |",
        "| --- | --- | --- | --- | --- |",
    ]
    for r in rows:
        p = r["plugin"]
        lines.append(f"| {r['id']} | {r['description']} | {r['verdict']} | `{p['file']}:{p['line']}` | {r['note']} |")
    (HERE / "evolve_parity.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    # 分组统计
    by_group: dict[str, dict[str, int]] = {}
    for r in rows:
        g = by_group.setdefault(r["group"], {v: 0 for v in VERDICTS})
        g[r["verdict"]] += 1
    print(f"OK: {len(rows)} items; " + ", ".join(f"{k}={v}" for k, v in counts.items()))
    for g, c in by_group.items():
        print(f"  {g}: " + ", ".join(f"{k}={v}" for k, v in c.items() if v))
    return 0


if __name__ == "__main__":
    sys.exit(main())
