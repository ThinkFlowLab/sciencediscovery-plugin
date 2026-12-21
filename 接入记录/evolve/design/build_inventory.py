#!/usr/bin/env python3
"""生成 Evolve 原版功能清单（MD + JSON），并校验形式完整性与出处可回查。

用法：
  python3 build_inventory.py [--repo /path/to/sciencediscovery] [--sample 5]

校验：
  1. 编号唯一；
  2. 每组编号从 1 连续；
  3. 描述不重复；
  4. 每项 source 文件存在且锚点文本在该文件中（自动解析首个匹配行号）；
  5. 每项 test 的用例名在该测试文件中能找到（没有直接单测的记为 None 并在清单中注明）。
"""
from __future__ import annotations

import argparse
import json
import random
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEFAULT_REPO = Path("/home/administrator/workspace/agent/dev/sciencediscovery_github")
VERSIONS = {
    "upstream": "3847d728a",
    "plugin": "bc1e375 (0.9.244)",
    "work_swarm": "v0.2.11.beta1",
}

# (id, description, (source_file, anchor), (test_file, test_name) | None)
GROUPS = [
    ("A", "设计会话与 /evolve-design 命令", [
        ("A1", "识别 /evolve-design 命令及其前导标志（--algorithm、--no-confirm、--allow-direct）",
         ("apps/desktop/src/evolve/command.ts", "export const EVOLVE_COMMAND"),
         ("apps/desktop/tests/evolve-model.test.ts", "the command parses only as the first word")),
        ("A2", "从命令中分离目标文本，保留多行与以 -- 开头的目标",
         ("apps/desktop/src/evolve/command.ts", "export function evolveCommandGoal"),
         ("apps/desktop/tests/evolve-model.test.ts", "a multi-line goal keeps its lines in the transcript form")),
        ("A3", "读取命令携带的算法与检查点节奏标志",
         ("apps/desktop/src/evolve/command.ts", "export function evolveCommandAlgorithm"),
         ("packages/schema/src/evolve-direction.test.ts", "evolve command helpers read and replace the algorithm without consuming task text or other flags")),
        ("A4", "解析 evolve-checkpoint 卡片（step/total/pace/title/正文），畸形卡片保留为代码块",
         ("apps/desktop/src/evolve/checkpoint.ts", "export function parseEvolveCheckpoint"),
         ("apps/desktop/tests/evolve-checkpoint.test.ts", "a checkpoint block becomes a card, and the prose around it stays prose")),
        ("A5", "识别纯文本检查点并按标记读取步骤，已确认的不再提示",
         ("apps/desktop/src/evolve/checkpoint.ts", "export interface ProseCheckpoint"),
         ("apps/desktop/tests/evolve-checkpoint.test.ts", "a checkpoint written as prose is read from its markers, not from a fence")),
        ("A6", "规则：检查点卡片正文可用带 info string 的代码块，但不能用裸围栏提前结束",
         ("apps/desktop/src/evolve/checkpoint.ts", "function findClose"),
         ("apps/desktop/tests/evolve-checkpoint.test.ts", "an untagged code block in the body does not end the card early")),
        ("A7", "自动节奏（--no-confirm / auto）下无卡片结束时由客户端续推下一步",
         ("apps/desktop/src/evolve/use-auto-continue.ts", "export function useAutoContinue"),
         ("apps/desktop/tests/evolve-auto-continue.test.ts", "a no-confirm turn that ends with no card and no search is pushed once")),
        ("A8", "设计停住时的提示卡：未出卡片、被拒绝的 create_evolve_run、确认提示",
         ("apps/desktop/src/views/EvolveStallNotice.tsx", "export function EvolveStallNotice"),
         ("apps/desktop/tests/evolve-stall-notice.test.tsx", "a stall with no card says the search has not started")),
        ("A9", "四个设计检查点的卡片规范（步骤 1–4、确认语与自动继续语、最后一步总是 auto）",
         ("skills/evolve-design/SKILL.md", "Four checkpoints, numbered 1 to 4"),
         ("apps/desktop/tests/evolve-checkpoint.test.ts", "two cards in one answer keep their order and their own steps")),
        ("A10", "evolve-design 技能文档：算法优先、节奏、隔离授权与四步设计流程",
         ("skills/evolve-design/SKILL.md", "## How to run this"), None),
        ("A11", "custom_script 参考文档：分片、结果文件、失败诊断与示例",
         ("skills/evolve-design/references/custom-script.md", "# Writing a `custom_script` evaluator"),
         ("services/evolve/tests/test_script_domain.py", "test_the_candidate_is_importable_under_the_name_it_was_promised")),
    ]),
    ("B", "提案、预检与区分度探针", [
        ("B1", "create_evolve_run 工具参数契约与必填项（mode/statement/howScored/expansions/workers 等）",
         ("packages/evolve/src/index.ts", "requiredArguments: [\"mode\", \"statement\", \"howScored\", \"expansions\", \"workers\"]"),
         ("services/api/src/evolution/proposal.test.ts", "a proposal with no mode is refused by name, not with a TypeError")),
        ("B2", "把对话中的提案翻译成 Run：内容落盘、冻结评分卡、计算哈希",
         ("services/api/src/evolution/proposal.ts", "export async function startProposedRun"),
         ("services/api/src/evolution/proposal.test.ts", "a coherent proposal becomes a run, and the probe")),
        ("B3", "同一会话已有运行中的搜索时拒绝第二个提案",
         ("services/api/src/evolution/proposal.ts", "startProposedRun"),
         ("services/api/src/evolution/proposal.test.ts", "a second search while one is running is refused before anything is spent")),
        ("B4", "预检：预算、token 下限随 thinking 设置、算法下限、修正建议",
         ("services/api/src/evolution/preflight.ts", "export async function preflight"),
         ("services/api/src/evolution/preflight.test.ts", "the token floor follows the thinking setting, not just the algorithm")),
        ("B5", "预检：扩展次数 1–40、工作器 1–8 且扩展数须能整除并行数、每 worker 至少 4 次",
         ("services/api/src/evolution/preflight.ts", "expansions_not_divisible"),
         ("services/api/src/evolution/preflight.test.ts", "expansions that do not divide by workers are refused")),
        ("B6", "平台隔离能力探测（Linux bwrap、macOS Seatbelt、Windows 需显式 opt-in/direct）",
         ("services/api/src/evolution/sandbox.ts", "export async function probeEvolveSandbox"),
         ("services/api/src/evolution/sandbox.test.ts", "macOS is answered without probing, and Linux is left to the probe")),
        ("B7", "无可信隔离的候选执行默认拒绝；带 allowUnisolated 只在 direct 且用户确认时放行",
         ("packages/schema/src/evolution.ts", "allowUnisolated?: boolean"),
         ("services/api/src/evolution/proposal.test.ts", "a goal records direct execution only when the host has none and the user allowed it")),
        ("B8", "区分度探针：基线 vs 损坏对照，平坦/需改进不足/已达阈值时拒绝",
         ("services/evolve/src/sciencediscovery_evolve/probe.py", "def run_probe"),
         ("services/evolve/tests/test_probe.py", "test_a_scorer_that_gives_everything_the_same_mark_is_flat")),
        ("B9", "探针：损坏对照本身无法评分时不算通过；判分自一致性（噪声大于差异）拒绝",
         ("services/evolve/src/sciencediscovery_evolve/probe.py", "def _refuse_noisy"),
         ("services/evolve/tests/test_probe.py", "test_a_judge_that_cannot_agree_with_itself_is_not_a_broken_starting_point")),
        ("B10", "探针：拒绝奖励不可导入/崩溃候选的评分器，拒绝诊断只有裸异常名的评分器",
         ("services/evolve/src/sciencediscovery_evolve/probe.py", "def _refuse_rewarding_the_unimportable"),
         ("services/evolve/tests/test_probe.py", "test_a_scoring_that_pays_for_failing_to_import_is_refused")),
        ("B11", "探针：拒绝候选修改输入后得分的评分器，拒绝无效/不可定位超时配置",
         ("services/evolve/src/sciencediscovery_evolve/probe.py", "def _refuse_input_mutation"),
         ("services/evolve/tests/test_probe.py", "test_a_scoring_that_pays_a_candidate_for_damaging_its_input_is_refused")),
        ("B12", "定向搜索的基线 JSON 字段解析与可编辑字段限制（上限 50，字段名可选中）",
         ("packages/schema/src/evolve-direction.ts", "export function evolveBaselineFields"),
         ("packages/schema/src/evolve-direction.test.ts", "direction refuses malformed baselines and out-of-scope editable lists")),
        ("B13", "evolve-input 方向块的解析、校验、剥离与回写命令标志",
         ("packages/schema/src/evolve-direction.ts", "export function readEvolveDirection"),
         ("packages/schema/src/evolve-direction.test.ts", "direction round trips only on an Evolve command with a terminal block")),
        ("B14", "模型生成定向搜索的 JSON 初稿（baseline + editable）并校验",
         ("services/api/src/evolution/direction-draft.ts", "export function parseEvolveDirectionDraft"),
         ("services/api/src/evolution/direction-draft.test.ts", "draft accepts plain and fenced JSON and keeps only distinct selectable top-level fields")),
        ("B15", "预算数字对外说明：扩展上限、每调用 token 上限、总 token/秒、thinking 折算",
         ("packages/schema/src/evolve-budget.ts", "export function evolvePerCallCeiling"),
         ("packages/schema/src/evolve-budget.test.ts", "each per-call ceiling leaves a different number of whole expansions")),
        ("B16", "模型 thinking 能力与控制字段判定（无控制字段/无 disabled/声明不支持）",
         ("services/api/src/evolution/model-thinking.ts", "export type ThinkingControlGap"),
         ("services/api/src/evolution/model-thinking.test.ts", "the plain OpenAI dialect has no field to turn thinking off with")),
        ("B17", "共享调用预算表：proposal 写出的上限与 preflight 要求的底线一致",
         ("services/api/src/evolution/call-budget.ts", "What one mutation call is allowed to spend"),
         ("services/api/src/evolution/call-budget.test.ts", "a reasoning ceiling clears each algorithm")),
    ]),
    ("C", "评分卡、归一化与结果", [
        ("C1", "四种归一化（identity/reciprocal/relative_to_baseline/clamp）统一转为越大越好",
         ("services/evolve/src/sciencediscovery_evolve/scorecard.py", "def normalize"),
         ("services/evolve/tests/test_scorecard.py", "test_every_normalisation_produces_higher_is_better")),
        ("C2", "归一化参考固定为基线，优于基线持续单调提升而不钉在 1",
         ("services/evolve/src/sciencediscovery_evolve/scorecard.py", "def normalize"),
         ("services/evolve/tests/test_scorecard.py", "test_the_reference_is_the_baseline_and_nothing_else")),
        ("C3", "权重按总和折算，aggregate 支持 weighted_sum 与 weighted_geomean",
         ("services/evolve/src/sciencediscovery_evolve/scorecard.py", "def aggregate"),
         ("services/evolve/tests/test_scorecard.py", "test_weights_that_do_not_sum_to_one_are_used_as_fractions")),
        ("C4", "硬约束违反只拒绝不扣分（constraint 与 score 分离）",
         ("services/evolve/src/sciencediscovery_evolve/scorecard.py", "def evaluate_constraints"),
         ("services/evolve/tests/test_scorecard.py", "test_the_veto_does_not_change_what_a_candidate_is_worth")),
        ("C5", "未测量 criterion 不违反约束；垃圾数值经钳制不逃逸",
         ("services/evolve/src/sciencediscovery_evolve/scorecard.py", "def _clamp"),
         ("services/evolve/tests/test_scorecard.py", "test_an_unmeasured_criterion_cannot_violate_a_constraint")),
        ("C6", "评分卡校验（criteria/weights/constraints/normalize 组合与阈值）",
         ("services/api/src/evolution/scorecard.ts", "export function validateScorecard"),
         ("services/api/src/evolution/scorecard.test.ts", "relative_to_baseline reads the baseline it is given, and nothing else")),
        ("C7", "TypeScript 与 Python 的评分/归一化结果逐用例一致",
         ("services/evolve/tests/test_scorecard.py", "def test_python_and_typescript_score_a_candidate_identically"),
         ("services/evolve/tests/test_scorecard.py", "test_python_and_typescript_score_a_candidate_identically")),
        ("C8", "outcome 保留原始测量值（rawCriteria），同名 score 不冲突",
         ("services/evolve/src/sciencediscovery_evolve/outcome.py", "def build_outcome"),
         ("services/evolve/tests/test_outcome.py", "test_custom_script_keeps_the_raw_measurement_of_a_criterion_named_score")),
        ("C9", "调度决策状态为纯函数：评价结果含 raw/normalized/gate/rollout 与拒绝类别",
         ("services/evolve/src/sciencediscovery_evolve/outcome.py", "def normalized_criteria"),
         ("services/evolve/tests/test_outcome.py", "test_the_same_measurements_score_the_same_under_any_criterion_name")),
    ]),
    ("D", "评分域（custom_script / test_gate / dataset_metric / llm_judge / npu_job）", [
        ("D1", "custom_script 在隔离目录以 __main__ 运行评估器并用 candidate 导入候选",
         ("services/evolve/src/sciencediscovery_evolve/script_domain.py", "def script_domain"),
         ("services/evolve/tests/test_script_domain.py", "test_the_candidate_is_importable_under_the_name_it_was_promised")),
        ("D2", "custom_script 只评分 SCIENCE_AGENT_SHARDS 指定分片，读取 SCIENCE_AGENT_RESULT",
         ("services/evolve/src/sciencediscovery_evolve/script_domain.py", "def _run_evaluator"),
         ("services/evolve/tests/test_script_domain.py", "test_only_the_shards_it_was_given_are_scored")),
        ("D3", "custom_script 候选 stdout 不影响结果；评估器崩溃归为运行故障而非坏候选",
         ("services/evolve/src/sciencediscovery_evolve/script_domain.py", "def _last_result"),
         ("services/evolve/tests/test_script_domain.py", "test_a_candidate_printing_on_stdout_does_not_disturb_the_result")),
        ("D4", "custom_script 缺失/空评估器拒绝；无结果或诊断传递到改进提示",
         ("services/evolve/src/sciencediscovery_evolve/script_domain.py", "def _diagnosis"),
         ("services/evolve/tests/test_script_domain.py", "test_an_evaluator_that_writes_nothing_names_itself_rather_than_the_candidate")),
        ("D5", "分片角色：同一种子同一槽位映射到分散用例，按 seed 洗牌",
         ("services/evolve/src/sciencediscovery_evolve/shard_roles.py", "def cases_for"),
         ("services/evolve/tests/test_script_domain.py", "test_slots_are_translated_into_scattered_case_ids")),
        ("D6", "test_gate：冻结文件（含 runner）在候选运行前恢复，防改测试/删测试",
         ("services/evolve/src/sciencediscovery_evolve/test_gate_domain.py", "def test_gate_domain"),
         ("services/evolve/tests/test_test_gate.py", "test_a_candidate_that_edits_the_tests_finds_them_restored")),
        ("D7", "test_gate：JUnit 报告解析为逐用例通过/失败；无报告是错误不是 0 分",
         ("services/evolve/src/sciencediscovery_evolve/test_gate_domain.py", "def _read_junit"),
         ("services/evolve/tests/test_test_gate.py", "test_a_junit_report_becomes_pass_or_fail_per_test")),
        ("D8", "test_gate：rollout/gate/test 用例组按种子分组且互不重叠",
         ("services/evolve/src/sciencediscovery_evolve/test_gate_domain.py", "def _roles"),
         ("services/evolve/tests/test_test_gate.py", "test_rollout_gate_and_test_groups_do_not_overlap")),
        ("D9", "dataset_metric：mae/rmse/r2/accuracy/seconds 指标定义与支持校验",
         ("services/evolve/src/sciencediscovery_evolve/measurement.py", "def supported_metric"),
         ("services/evolve/tests/test_measurement.py", "test_metrics_agree_with_their_definitions")),
        ("D10", "dataset_metric：缺少数据集/缺 gate 分片/不支持指标时明确拒绝",
         ("services/evolve/src/sciencediscovery_evolve/measurement.py", "def load_dataset"),
         ("services/evolve/tests/test_measurement.py", "test_a_dataset_missing_gate_shards_is_refused")),
        ("D11", "dataset_metric：按行分片测量，候选返回 NaN/预测数不符判失败",
         ("services/evolve/src/sciencediscovery_evolve/measurement.py", "def measure_shards"),
         ("services/evolve/tests/test_measurement.py", "test_a_candidate_returning_nan_is_a_failure_not_a_score")),
        ("D12", "测量执行：多个 criterion 共享同数据集时每分片只执行一次，rollout 与 gate 分开测量",
         ("services/evolve/src/sciencediscovery_evolve/measurement.py", "class Measurement"),
         ("services/evolve/tests/test_measurement.py", "test_two_criteria_over_one_dataset_cost_one_execution_per_shard")),
        ("D13", "数据集分片规划：同种子同切分、确定性洗牌、角色顺序、样本不足拒绝",
         ("services/api/src/evolution/dataset.ts", "The split is decided"),
         ("services/api/src/evolution/dataset.test.ts", "the same seed stages the same split")),
        ("D14", "llm_judge：盲评样本取中位数，离散度超阈值记为不可判定而非 0 分",
         ("services/evolve/src/sciencediscovery_evolve/judge_domain.py", "def judge_domain"),
         ("services/evolve/tests/test_judge_domain.py", "test_the_median_decides_not_a_single_sample")),
        ("D15", "llm_judge：评分回复转数字、越界钳制、空候选不付费、仅展示量表和候选",
         ("services/evolve/src/sciencediscovery_evolve/judge_domain.py", "def _first_number"),
         ("services/evolve/tests/test_judge_domain.py", "test_a_judge_answering_outside_the_scale_is_clamped_not_believed")),
        ("D16", "llm_judge：候选取 fenced 文本块/未围栏文本，采用最长块避免收进解释",
         ("services/evolve/src/sciencediscovery_evolve/text_candidate.py", "def extract_text"),
         ("services/evolve/tests/test_judge_domain.py", "test_the_longest_block_wins_so_an_explanation_is_not_adopted")),
        ("D17", "npu_job：固定程序在会话选定 Runner/NPU 上执行，候选作为数据，签名请求",
         ("services/evolve/src/sciencediscovery_evolve/npu_job.py", "def npu_domain"),
         ("services/evolve/tests/test_npu_direction.py", "test_a_directed_search_rejects_a_free_edit_and_a_fixed_field")),
        ("D18", "npu_job：缺失/非数值结果不记 0；结果解释与搜索分数字段映射",
         ("services/evolve/src/sciencediscovery_evolve/npu_job.py", "def interpret_npu_job"),
         ("services/evolve/tests/test_npu_direction.py", "test_a_missing_or_non_npu_result_is_not_stored_as_zero")),
        ("D19", "evaluator_support：带超时的子进程调用、只给候选自身副本、记录失败行号",
         ("services/evolve/src/sciencediscovery_evolve/evaluator_support.py", "def call_with_deadline"),
         ("services/evolve/tests/test_evaluator_support.py", "test_a_call_that_never_returns_is_stopped_before_the_deadline_is_reported")),
        ("D20", "evaluator_support：父进程消失时结束孤儿评估器，Windows/Linux 分别处理",
         ("services/evolve/src/sciencediscovery_evolve/evaluator_support.py", "def _guard_against_an_orphaned_call"),
         ("services/evolve/tests/test_evaluator_support.py", "test_each_call_is_recorded_so_a_deadline_can_be_observed")),
    ]),
    ("E", "搜索引擎与事件", [
        ("E1", "RunSpec 与 Engine 协议：算法、预算、评分卡、shards、沙箱、模型代理入口",
         ("services/evolve/src/sciencediscovery_evolve/engine.py", "class RunSpec"),
         ("services/evolve/tests/test_puct_engine.py", "test_a_search_emits_the_sequence_the_rest_of_the_system_reads")),
        ("E2", "PUCT 引擎主循环：选择、扩展、评估、合并，输出完整事件序列",
         ("services/evolve/src/sciencediscovery_evolve/puct_engine.py", "class PuctEngine"),
         ("services/evolve/tests/test_puct_engine.py", "test_the_winner_is_measured_once_on_shards_that_took_no_part")),
        ("E3", "PUCT：失败候选仍进入树并计合法节点，不改变后续 rank 分母",
         ("services/evolve/src/sciencediscovery_evolve/puct_engine.py", "def _node"),
         ("services/evolve/tests/test_puct_engine.py", "test_a_failed_candidate_still_enters_the_tree")),
        ("E4", "PUCT：约束违反为带 constraint 名称的拒绝，非普通失败",
         ("services/evolve/src/sciencediscovery_evolve/puct_engine.py", "def on_event"),
         ("services/evolve/tests/test_puct_engine.py", "test_a_constraint_violation_is_a_refusal_that_names_the_constraint")),
        ("E5", "PUCT：空回复/思考截断/超时分别归因，空回复不是 0 分节点",
         ("services/evolve/src/sciencediscovery_evolve/puct_engine.py", "def note_empty"),
         ("services/evolve/tests/test_puct_engine.py", "test_an_empty_reply_is_an_invalid_node_not_a_node_that_scored_zero")),
        ("E6", "PUCT：探索参数 cPuct 与 priorExponent（模型 PROMISE 评分），默认与上游逐位一致",
         ("services/evolve/src/sciencediscovery_evolve/puct_engine.py", "def _prior_exponent"),
         ("services/evolve/tests/test_prior.py", "test_the_default_is_upstream_to_the_floating_point_bit")),
        ("E7", "PUCT：token 预算停止仍做最终 held-out 复评并保留真实停止原因",
         ("services/evolve/src/sciencediscovery_evolve/puct_engine.py", "def _final_held_out"),
         ("services/evolve/tests/test_puct_engine.py", "test_a_token_budget_stop_still_scores_the_winner_on_the_held_out_shards")),
        ("E8", "PUCT：用户停止/墙钟停止不做事后复评；评估中停止记为未评估",
         ("services/evolve/src/sciencediscovery_evolve/puct_engine.py", "def _cancellation_reason"),
         ("services/evolve/tests/test_puct_engine.py", "test_a_user_stop_is_obeyed_without_a_final_evaluation")),
        ("E9", "PUCT：并行 worker 批次（每批同步派发，slot 预留，聚合本地计分）",
         ("services/evolve/src/sciencediscovery_evolve/puct_engine.py", "def _stages_rows"),
         ("services/evolve/tests/test_puct_engine.py", "test_a_wall_clock_stop_is_obeyed_without_a_final_evaluation")),
        ("E10", "PUCT：委托 vendor FlatPuct/Tree，选择与回传与上游 futs 一致",
         ("services/evolve/src/sciencediscovery_evolve/vendor/puct/search.py", "class PuctStrategy"),
         ("services/evolve/tests/test_puct_fidelity.py", "test_puct_matches_the_upstream_unit_test")),
        ("E11", "PUCT：只选择 rank 与 PUCT 公式，单节点 rank=0.5，visit 绝对计数",
         ("services/evolve/src/sciencediscovery_evolve/vendor/puct/tree.py", "class PuctTree"),
         ("services/evolve/tests/test_puct_fidelity.py", "test_a_lone_node_ranks_one_half")),
        ("E12", "PUCT：沙箱能力门禁（bwrap/seatbelt/direct），无后端拒绝而非无隔离运行",
         ("services/evolve/src/sciencediscovery_evolve/vendor/puct/sandbox.py", "def detect_local_capability"),
         ("services/evolve/tests/test_puct_sandbox.py", "test_no_backend_refuses_rather_than_running_unconfined")),
        ("E13", "OpenEvolve 引擎：岛屿归档主循环与 selected/seeded/expanded/evaluated/inserted/migrated 事件",
         ("services/evolve/src/sciencediscovery_evolve/openevolve_engine.py", "class OpenEvolveEngine"),
         ("services/evolve/tests/test_openevolve_engine.py", "test_inserted_emits_events_inserted")),
        ("E14", "OpenEvolve：depth 沿父链而非迭代序号；未知父节点 depth=0",
         ("services/evolve/src/sciencediscovery_evolve/openevolve_engine.py", "def _attempt_depth"),
         ("services/evolve/tests/test_openevolve_engine.py", "test_expanded_depth_is_ancestry_not_the_iteration_ordinal")),
        ("E15", "OpenEvolve：单 worker serial、多 worker async 模式选择与拒绝未知模式",
         ("services/evolve/src/sciencediscovery_evolve/openevolve_engine.py", "def _mode"),
         ("services/evolve/tests/test_openevolve_engine.py", "test_mode_defaults_to_async_for_many_workers")),
        ("E16", "OpenEvolve：全部失败判 failed、分数全同给出告警、停止原因记录",
         ("services/evolve/src/sciencediscovery_evolve/openevolve_engine.py", "def finish"),
         ("services/evolve/tests/test_openevolve_engine.py", "test_finish_carries_why_the_run_stopped_early")),
        ("E17", "OpenEvolve 适配器与上游一致（组合指标、basin 阈值、源代码导入校验）",
         ("services/evolve/src/sciencediscovery_evolve/vendor/openevolve/search.py", "class"),
         ("services/evolve/tests/test_openevolve_fidelity.py", "test_combined_metrics_weights_and_basin_multiplier")),
        ("E18", "Stub 引擎：确定性事件序列、可复现的拒绝与终态",
         ("services/evolve/src/sciencediscovery_evolve/stub_engine.py", "class StubEngine"),
         ("services/evolve/tests/test_stub_engine.py", "test_the_sequence_is_the_documented_shape")),
        ("E19", "事件流 EventStream：严格递增 sequence、有限数值过滤、NDJSON 编码",
         ("services/evolve/src/sciencediscovery_evolve/events.py", "class EventStream"),
         ("services/evolve/tests/test_stub_engine.py", "test_the_whole_stream_is_strict_json")),
        ("E20", "完成度/接受证据：paired gate evidence 二项符号检验与 verdict",
         ("services/evolve/src/sciencediscovery_evolve/acceptance.py", "def paired_evidence"),
         ("services/evolve/tests/test_acceptance.py", "test_eight_wins_and_no_losses_is_established")),
        ("E21", "定向编辑记忆：重复编辑不占槽、故障重试上限、回退访问计数",
         ("services/evolve/src/sciencediscovery_evolve/directed_memory.py", "class EditMemory"),
         ("services/evolve/tests/test_npu_direction.py", "test_a_fixed_field_is_rejected_before_scoring_and_not_as_zero")),
        ("E22", "定向搜索约束：仅允许可编辑字段，基线外字段编辑被拒",
         ("services/evolve/src/sciencediscovery_evolve/direction.py", "def bound_domain"),
         ("services/evolve/tests/test_npu_direction.py", "test_a_directed_search_rejects_a_free_edit_and_a_fixed_field")),
        ("E23", "变异提示词：携带评分标准、约束、近期历史、失败反馈与修复提示",
         ("services/evolve/src/sciencediscovery_evolve/prompt.py", "def mutation_prompt"),
         ("services/evolve/tests/test_script_domain.py", "test_every_code_template_asks_for_one_change_not_a_rewrite")),
        ("E24", "候选源码存储：按 runId+codeHash 内容寻址读取候选源码与沙箱运行",
         ("services/evolve/src/sciencediscovery_evolve/candidates.py", "class CandidateStore"),
         ("services/evolve/tests/test_puct_sandbox.py", "test_candidate_sources_are_addressed_by_content")),
    ]),
    ("F", "预算、中断、完成与依赖", [
        ("F1", "运行预算上限：每调用 token 下限随算法与 thinking 而变，安静运行用工作上限",
         ("packages/schema/src/evolve-budget.ts", "export const EVOLVE_MIN_TOKENS_PER_CALL"),
         ("packages/schema/src/evolve-budget.test.ts", "the run limits the dialog states are the ones the server applies")),
        ("F2", "预算固定项：扩展 1–40、worker 1–8、总 token 600000、总时长 7200 秒、候选超时 180 秒",
         ("packages/schema/src/evolve-budget.ts", "export const EVOLVE_MAX_TOKENS"),
         ("packages/schema/src/evolve-budget.test.ts", "only a run-budget name gets the reference hint")),
        ("F3", "模型补全请求：瞬态 HTTP 重试、429 Retry-After、断流重试与不重复计费",
         ("services/evolve/src/sciencediscovery_evolve/completion.py", "def completion_for"),
         ("services/evolve/tests/test_completion.py", "test_transient_http_failure_retries_then_succeeds")),
        ("F4", "停止原因归一化（user/budget/disconnect）与 StopGate 传递",
         ("services/evolve/src/sciencediscovery_evolve/cancellation.py", "class StopGate"),
         ("services/evolve/tests/test_server.py", "test_a_stop_request_carries_its_cause_into_the_engine")),
        ("F5", "停止后不再发模型请求/不再开始评估；预算停止保留收尾复评",
         ("services/evolve/src/sciencediscovery_evolve/cancellation.py", "def stop_allows_finalization"),
         ("services/evolve/tests/test_server.py", "test_a_stopped_run_sends_no_further_model_requests")),
        ("F6", "丢失扩展统计：仅可重试的提供者错误计入 droppedExpansions 并带原始原因",
         ("services/evolve/src/sciencediscovery_evolve/outcome.py", "def raw_measurements"),
         ("services/evolve/tests/test_dropped_expansions.py", "test_the_terminal_event_carries_the_count_and_the_raw_reasons")),
        ("F7", "候选依赖预置：按包名检查缺失、拒绝可重定向来源的参数注入",
         ("services/evolve/src/sciencediscovery_evolve/provision.py", "def ensure"),
         ("services/evolve/tests/test_provision.py", "test_anything_that_could_redirect_where_a_package_comes_from_is_refused")),
        ("F8", "可中止子进程：停止时杀掉整个进程树，超时仍生效",
         ("services/evolve/src/sciencediscovery_evolve/sandbox_run.py", "def run_killable"),
         ("services/evolve/tests/test_sandbox_run.py", "test_a_stop_kills_what_the_process_spawned")),
        ("F9", "内部服务令牌鉴权（Bearer，仅环回）",
         ("services/evolve/src/sciencediscovery_evolve/auth.py", "def require_internal_token"),
         ("services/evolve/tests/test_server.py", "test_the_token_is_enforced_when_configured")),
        ("F10", "日志脱敏：凭证/Authorization 在日志消息中被替换",
         ("services/evolve/src/sciencediscovery_evolve/logging_config.py", "class _RedactingFormatter"),
         ("services/evolve/tests/test_logging_config.py", "test_credentials_are_redacted_from_log_messages")),
    ]),
    ("G", "边车 HTTP 服务与事件流", [
        ("G1", "GET /health 返回状态与运行中数量，无需鉴权",
         ("services/evolve/src/sciencediscovery_evolve/server.py", "def health"),
         ("services/evolve/tests/test_server.py", "test_health_needs_no_auth")),
        ("G2", "POST /runs 以请求连接作为运行存活信号，按 NDJSON 流式返回事件",
         ("services/evolve/src/sciencediscovery_evolve/server.py", "def start_run"),
         ("services/evolve/tests/test_server.py", "test_a_run_streams_ndjson_records")),
        ("G3", "事件序列号可从 resume_from_sequence 续传，不重发已确认事件",
         ("services/evolve/src/sciencediscovery_evolve/server.py", "resume_from_sequence"),
         ("services/evolve/tests/test_server.py", "test_sequence_numbers_can_resume")),
        ("G4", "未知算法或引擎名返回 400 拒绝",
         ("services/evolve/src/sciencediscovery_evolve/server.py", "_ALGORITHMS = "),
         ("services/evolve/tests/test_server.py", "test_an_unknown_algorithm_is_refused")),
        ("G5", "POST /runs/{id}/stop：原因与理由可选，未知 search 不算错误，裸请求视为用户停止",
         ("services/evolve/src/sciencediscovery_evolve/server.py", "def stop_run"),
         ("services/evolve/tests/test_server.py", "test_a_bare_stop_request_is_a_user_stop")),
        ("G6", "静默流每 15 秒发空行心跳，不占序列号也不写入事件日志",
         ("services/evolve/src/sciencediscovery_evolve/server.py", "_HEARTBEAT_SECONDS"),
         ("services/evolve/tests/test_server.py", "test_a_quiet_stream_is_kept_alive_rather_than_left_to_time_out")),
        ("G7", "客户端断开即按 disconnect 停止运行；停止后清理 in-flight 登记",
         ("services/evolve/src/sciencediscovery_evolve/server.py", "def _run_events"),
         ("services/evolve/tests/test_server.py", "test_a_client_disconnect_stops_the_run_as_a_disconnect")),
        ("G8", "同一 search_id 在飞行中重复提交被拒绝；引擎异常以 failed 终态收尾",
         ("services/evolve/src/sciencediscovery_evolve/server.py", "start_run"),
         ("services/evolve/tests/test_server.py", "test_a_duplicate_search_id_is_refused_while_the_first_run_is_in_flight")),
        ("G9", "边车启动时结算上次进程遗留的孤儿 Idea research 并回填摘要",
         ("services/evolve/src/sciencediscovery_evolve/server.py", "async def lifespan"),
         ("services/evolve/tests/test_server.py", "test_startup_settles_a_research_a_previous_process_left_running")),
        ("G10", "运行请求携带 run 级模型代理令牌，不携带服务商密钥",
         ("services/evolve/src/sciencediscovery_evolve/server.py", "class RunRequest"),
         ("services/evolve/tests/test_server.py", "test_a_run_carries_a_proxy_token_and_never_a_provider_key")),
    ]),
    ("H", "控制面编排、持久化与恢复", [
        ("H1", "运行生命周期编排：启动、事件落盘、订阅分发、终态收敛",
         ("services/api/src/evolution/orchestrator.ts", "The `/evolve-design` run lifecycle"),
         ("services/api/src/evolution/orchestrator.test.ts", "a full run is persisted, published and settled")),
        ("H2", "事件日志为真源：watermark 幂等重放、过滤重复事件",
         ("services/api/src/evolution/store.ts", "export function makeEventRecords"),
         ("services/api/src/evolution/store.test.ts", "replaying the same batch is a no-op: the log and the watermark do not move")),
        ("H3", "运行记录存储：创建/列表按会话过滤/旧算法名归一化读回",
         ("services/api/src/evolution/store.ts", "export function assertValidRunId"),
         ("services/api/src/evolution/store.test.ts", "a run stored under the old algorithm name still reads back")),
        ("H4", "边车 NDJSON 解析：跨块记录、逐字节、坏行跳过、撕裂尾行丢弃、心跳非记录",
         ("services/api/src/evolution/sidecar.ts", "export async function* parseNdjsonStream"),
         ("services/api/src/evolution/sidecar.test.ts", "a record split across chunk boundaries is not lost")),
        ("H5", "HTTP 路由：run 事件可 SSE 实时播放与 JSON 回放（?after= 续传）",
         ("services/api/src/evolution/routes.ts", "export async function handleRunEvents"),
         ("services/api/src/evolution/routes.test.ts", "the same events are readable as JSON, and resumable with ?after=")),
        ("H6", "HTTP 路由：按会话列 run、按 id 读候选、拒绝路径穿越/未知 id",
         ("services/api/src/evolution/routes.ts", "export async function handleListRuns"),
         ("services/api/src/evolution/routes.test.ts", "an unknown run 404s, and an id that could escape the data dir does too")),
        ("H7", "停止运行：会话作用域、终态直接返回、未知 id 列出本会话 run",
         ("services/api/src/evolution/stop-run.ts", "What stopping a search needs"),
         ("services/api/src/evolution/stop-run.test.ts", "a run belonging to another session is refused and is not stopped")),
        ("H8", "失败重试：由持久化 goal 重建 run；非失败/会话忙/未知 run 拒绝",
         ("services/api/src/evolution/routes.ts", "export async function handleRetryRun"),
         ("services/api/src/evolution/routes.test.ts", "retrying a failed run re-creates it from the persisted goal")),
        ("H9", "运行终止保证：流无终端事件记失败；无法持久化的记录停止搜索",
         ("services/api/src/evolution/orchestrator.ts", "Two invariants the rest of the feature leans on"),
         ("services/api/src/evolution/orchestrator.test.ts", "a stream that ends without a terminal event fails the run rather than hanging")),
        ("H10", "llm 代理：run-scoped token 只能调用一个 run 的补全，结束即撤销",
         ("services/api/src/evolution/llm-proxy.ts", "export async function handleEvolveCompletion"),
         ("services/api/src/evolution/llm-proxy.test.ts", "a run token buys exactly one run")),
        ("H11", "llm 代理采用会话模型、透传用量（未知不记 0），429 转发重试延迟",
         ("services/api/src/evolution/llm-proxy.ts", "The search's model calls, proxied"),
         ("services/api/src/evolution/llm-proxy.test.ts", "a provider that reports no usage is recorded as unknown, not as zero")),
        ("H12", "Runner 代理：NPU 作业使用会话选定 Runner/权限 epoch，提交后状态/取消留在原 runner",
         ("services/api/src/evolution/runner-proxy.ts", "export async function handleEvolveRunner"),
         ("services/api/src/evolution/runner-proxy.test.ts", "poll and cancel stay on the accepting runner after runner and card selection changes")),
        ("H13", "删除会话/项目时停止并结算其存活的 evolve 搜索，不碰其他会话/已结束记录",
         ("services/api/src/evolution/deletion.ts", "export async function stopEvolveRunsForSessions"),
         ("services/api/src/evolution/deletion.test.ts", "deleting a Session stops and settles a live search it owns")),
        ("H14", "研究包携带 run 记录与事件，导入时校验并在新会话 id 下恢复",
         ("services/api/src/evolution/package.ts", "Carrying a session's evolve runs through a research package"),
         ("services/api/src/evolution/package.test.ts", "a run that was still executing at export time is restored as stopped")),
        ("H15", "图镜像：运行事件批量写入科学记忆图，失败不影响搜索",
         ("packages/memory/src/memory-graph.ts", "export class MemoryGraphSink"),
         ("services/api/src/evolution/graph-mirror.test.ts", "a graph that refuses the write never reaches the run")),
        ("H16", "可用性：未初始化 Evolve 拒绝操作、显式 Init 并发/等待、健康与认证探测",
         ("services/api/src/evolution/availability.ts", "export class EvolveUnavailableError"),
         ("services/api/src/evolution/availability.test.ts", "explicit Init waits for an earlier status response and concurrent Init/status share its result")),
        ("H17", "候选源读取：按 runId+hash 读取候选，拒绝非法 hash/路径穿越",
         ("services/api/src/evolution/candidates.ts", "Reading the candidate sources the sidecar wrote"),
         ("services/api/src/evolution/candidates.test.ts", "a candidate is found by the hash the event stream carries")),
        ("H18", "旧版/快照 runs：从研究包恢复的 run 永不视为本机存活搜索",
         ("packages/schema/src/evolution.ts", "export function isEvolveRunLive"),
         ("packages/schema/src/evolution.test.ts", "a run restored from a package is never a live search, whatever status it carries")),
        ("H19", "运行状态与终态枚举、失败码分类（service_restart/sidecar_disconnected/sidecar_unavailable/search_failed）",
         ("packages/schema/src/evolution.ts", "export type EvolveRunFailureCode"),
         ("apps/desktop/src/evolve/status.ts", "export function evolveFailureLabel")),
    ]),
    ("I", "桌面与网页界面（面板、图表、Diff、回放）", [
        ("I1", "会话内 Evolve 运行卡片：名称、耗时、状态、失败原因与重试按钮",
         ("apps/web/src/evolve/EvolveRunCard.tsx", "export function EvolveRunCard"),
         ("apps/desktop/tests/evolve-ui.test.tsx", "pressing stop is busy and disabled until the run settles, not until the request returns")),
        ("I2", "任务面板全屏：总览、分数曲线、树、预算、停止按钮与 Esc 退出",
         ("apps/web/src/evolve/EvolvePanel.tsx", "The full-screen shell a search runs in"),
         ("apps/desktop/tests/evolve-ui.test.tsx", "the task panel leads with the totals, the chart, the tree and the budget")),
        ("I3", "运行卡片状态标签与不可用 sidecar 的独立翻译",
         ("apps/desktop/src/evolve/status.ts", "export function evolveStatusLabel"),
         ("apps/desktop/tests/evolve-ui.test.tsx", "an unavailable sidecar has its own translated reason")),
        ("I4", "事件归约：候选视图、水位线幂等重放、失败候选不获选、四种判定区分",
         ("apps/desktop/src/evolve/model.ts", "export function reduceEvolveRecord"),
         ("apps/desktop/tests/evolve-model.test.ts", "a failed candidate never wins, even above the field")),
        ("I5", "搜索头条分数：优先 gate，未获胜时回退基线，失败候选永不为头条",
         ("apps/desktop/src/evolve/model.ts", "export function headlineScore"),
         ("apps/desktop/tests/evolve-model.test.ts", "the headline prefers the gate score, and the baseline before any winner")),
        ("I6", "丢失扩展提示：数量与原因，全部丢失时不声称分数",
         ("apps/desktop/src/evolve/status.ts", "export function evolveDroppedNotice"),
         ("apps/desktop/tests/evolve-dropped-notice.test.ts", "a run that lost expansions says how many, and why")),
        ("I7", "文本 Diff：插入/删除/替换可见、上下文折叠、超大候选降级不冻结页面",
         ("apps/web/src/evolve/text-diff.ts", "export function diffLines"),
         ("apps/web/tests/EvolveDashboard.test.tsx", "an insertion is an insertion, not a rewrite")),
        ("I8", "分数图表：rollout/gate/test 三条测量线分开，失败扩展为轴上一点",
         ("apps/web/src/evolve/ScoreChart.tsx", "export function"),
         ("apps/web/tests/EvolveDashboard.test.tsx", "the chart keeps the three measurements apart")),
        ("I9", "候选流：四类结果文案、取消候选既非接受也非失败、违规约束单列",
         ("apps/web/src/evolve/CandidateStream.tsx", "export function"),
         ("apps/web/tests/EvolveDashboard.test.tsx", "the stream names which of four things happened")),
        ("I10", "候选详情：Diff 与失败原因、被拦截候选不展示、约束违反不当普通失败",
         ("apps/web/src/evolve/CandidateDetail.tsx", "export function"),
         ("apps/web/tests/EvolveDashboard.test.tsx", "a violated constraint is not filed as an ordinary failure")),
        ("I11", "搜索图布局：深度/兄弟序的确定性坐标，增量补丁不移动既有节点，孤立候选居中",
         ("apps/web/src/evolve/search-graph-layout.ts", "export function"),
         ("apps/web/tests/Evolve.test.tsx", "coordinates are a formula over depth and sibling order, not a solver")),
        ("I12", "搜索图表格：通道齐全、判定本地化、不打印引擎内部名",
         ("apps/web/src/evolve/SearchGraphTable.tsx", "export function"),
         ("apps/web/tests/Evolve.test.tsx", "the table prints verdicts, not the engine")),
        ("I13", "候选网格视图：OpenEvolve 岛屿分带、超过上限显示最优",
         ("apps/web/src/evolve/SearchCellGrid.tsx", "export function"),
         ("apps/web/tests/Evolve.test.tsx", "openevolve bands the islands apart")),
        ("I14", "预算条：进度按预算封顶、显示 tokens",
         ("apps/web/src/evolve/BudgetBar.tsx", "export function"),
         ("apps/web/tests/Evolve.test.tsx", "progress is bounded by the budget")),
        ("I15", "算法选择器：PUCT/OpenEvolve 选择与命令标志同步",
         ("apps/web/src/evolve/EvolveAlgorithmPicker.tsx", "export function"),
         ("apps/desktop/tests/evolve-model.test.ts", "only the skill the command names opens the setup dialog")),
        ("I16", "设置/初始化门槛：未就绪与初始化中禁用操作、显式 Init、状态轮询防陈旧覆盖",
         ("apps/web/src/evolve/EvolveSetup.tsx", "export function useEvolveStatus"),
         ("apps/web/tests/EvolveSetup.test.tsx", "Init is explicit, reports progress, adopts readiness and allows retry after failure")),
        ("I17", "运行轮询：活跃卡片轮询、终态停止、卸载清理定时器、陈旧应答丢弃",
         ("apps/web/src/evolve/useEvolveRunPolling.ts", "export function"),
         ("apps/web/tests/EvolveRunPolling.test.tsx", "active cards poll, terminal and failed lists stop, and unmount clears the timer")),
        ("I18", "标题压缩：长目标取首句/截断加省略号，去掉「任务：」标签",
         ("apps/web/src/evolve/model.ts", "export function"),
         ("apps/web/tests/EvolveTitle.test.tsx", "a long brief becomes its first sentence, without the 任务： label")),
        ("I19", "断流恢复策略：最多 3 次、间隔 2 秒；正常结束不重连",
         ("apps/desktop/src/evolve/resume-policy.ts", "export function decideResume"),
         ("apps/desktop/tests/evolve-resume-policy.test.ts", "a dropped stream is resumed at most three times, two seconds apart")),
        ("I20", "桌面运行轮询：恢复运行、失败容忍、会话切换不继承、隐藏窗口暂停、状态刷新",
         ("apps/desktop/src/evolve/use-evolve.ts", "export function useEvolve"),
         ("apps/desktop/tests/evolve-poll.test.ts", "a session switch does not inherit the previous session")),
        ("I21", "定向输入 UI：字段选择与方向对话框、基线编辑",
         ("apps/web/src/evolve/DirectionDialog.tsx", "export function"),
         ("packages/schema/src/evolve-direction.test.ts", "direction round trips only on an Evolve command with a terminal block")),
        ("I22", "运行回放：候选源码重建、事件序列可回放",
         ("services/evolve/tests/test_puct_engine.py", "def test_a_search_emits_the_sequence_the_rest_of_the_system_reads"),
         ("services/evolve/tests/test_puct_engine.py", "test_a_search_emits_the_sequence_the_rest_of_the_system_reads")),
    ]),
    ("J", "对话轨迹视图与导出", [
        ("J1", "轨迹账本：主/子 Agent 每请求的回复、工具调用/结果、MCP 调用逐行构建",
         ("apps/desktop/src/app/trajectory-ledger.ts", "export function buildLedger"),
         ("apps/desktop/tests/trajectory-ledger.test.ts", "draws one row per recorded reply, call, result and MCP invocation of the main agent")),
        ("J2", "轨迹账本：从全索引编号请求、窗口分页、压缩标记置于请求行前、重试标记",
         ("apps/desktop/src/app/trajectory-ledger.ts", "export function latestRequestWindow"),
         ("apps/desktop/tests/trajectory-ledger.test.ts", "marks a re-assembled request as a retry and withholds its superseded rows")),
        ("J3", "轨迹账本：子 Agent 任务调用配对与孤立子 Agent 分组",
         ("apps/desktop/src/app/trajectory-ledger.ts", "export interface LedgerSubagent"),
         ("apps/desktop/tests/trajectory-ledger.test.ts", "pairs a task call with the sub-agent delegated from its run")),
        ("J4", "轨迹搜索：仅匹配行展示字段、忽略大小写、折叠工具调用结果、按子 Agent 标签查找",
         ("apps/desktop/src/app/trajectory-search.ts", "export function matchesQuery"),
         ("apps/desktop/tests/trajectory-search.test.ts", "folds tool calls and results, but never a delegation row")),
        ("J5", "轨迹时间轴：缩放/平移不越界、像素与时间互映、等宽/真实时间布局、密集降采样",
         ("apps/desktop/src/app/trajectory-time-scale.ts", "export function zoomDomain"),
         ("apps/desktop/tests/trajectory-time-scale.test.ts", "zooms around the cursor and stays inside the recorded span")),
        ("J6", "轨迹视图：绘制请求行/记录项/首提示、展开子 Agent、空会话说明、翻页",
         ("apps/desktop/src/views/Trajectory.tsx", "export function Trajectory"),
         ("apps/desktop/tests/trajectory-view.test.tsx", "draws the request rows, the recorded entries and the first prompt")),
        ("J7", "轨迹视图：实时轮询、原始 JSON 预览、筛选与折叠工具栏、命中项定位",
         ("apps/desktop/src/views/TrajectoryTimeline.tsx", "export function TrajectoryTimeline"),
         ("apps/desktop/tests/trajectory-view.test.tsx", "filters the ledger by what a row says and opens the fold that hides a hit")),
        ("J8", "NDJSON 导出：标题清洗与分钟时间戳、文件名按编码字节截断、先选目的地再请求",
         ("apps/desktop/src/app/trajectory-export.ts", "export async function saveTrajectoryExport"),
         ("apps/desktop/tests/trajectory-export.test.ts", "asks for a destination before it fetches, so a cancel costs no request")),
        ("J9", "NDJSON 导出：取消保存不发请求、流式写入、写入失败上报、浏览器回退下载",
         ("apps/desktop/src/app/trajectory-export.ts", "export interface TrajectoryExportOptions"),
         ("apps/desktop/tests/trajectory-export.test.ts", "streams the response into the destination the shell issued")),
        ("J10", "轨迹 API 客户端：按 id 读节点、批量请求逗号分隔 id、空列表本地应答、转发 abort",
         ("apps/desktop/src/api/trajectory.ts", "export"),
         ("apps/desktop/tests/api-trajectory.test.ts", "asks for a batch of requests as one comma-separated ids parameter")),
    ]),
    ("K", "单轮用量与设置用量对账", [
        ("K1", "单轮用量按持久化 run ID 匹配，保留后端总计，不混入其他轮次",
         ("apps/desktop/src/app/use-turn-usage.ts", "export function indexTurnUsage"),
         ("apps/desktop/tests/turn-usage.test.tsx", "turn usage uses durable run IDs, keeps the backend total and does not mix in other turns")),
        ("K2", "部分报告保持部分，已报告 0 与缺失缓存字段可区分",
         ("apps/desktop/src/app/use-turn-usage.ts", "export interface TurnUsageData"),
         ("apps/desktop/tests/turn-usage.test.tsx", "partial reports stay partial; reported zero and absent cache fields remain distinct")),
        ("K3", "单轮用量展示：完成回答旁显示紧凑条目，流式正文不显示；会话 usage 端点按 session id 编码",
         ("apps/desktop/src/views/TurnUsage.tsx", "export function TurnUsage"),
         ("apps/desktop/tests/turn-usage.test.tsx", "a completed answer has a compact per-turn usage entry beside copy; streaming prose has none")),
        ("K4", "会话切换忽略过期用量应答，普通重渲染不重复请求",
         ("apps/desktop/src/app/use-turn-usage.ts", "export function useTurnUsage"),
         ("apps/desktop/tests/turn-usage.test.tsx", "session switches ignore delayed usage and ordinary rerenders do not request again")),
        ("K5", "用量读取失败可重试，刷新失败保留上次确认数据",
         ("apps/desktop/src/views/TurnUsage.tsx", "export function TurnUsageDetails"),
         ("apps/desktop/tests/turn-usage.test.tsx", "failed usage can be retried and a failed refresh retains the last confirmed data")),
        ("K6", "用量设置日期范围按本地日历日，跨时区/夏令时/跨月边界正确",
         ("apps/desktop/src/app/usage-format.ts", "export function usageFilters"),
         ("apps/desktop/tests/model-usage-settings.test.tsx", "usage date ranges use local calendar days across time zones, DST and month boundaries")),
        ("K7", "日模型聚合保留 profile、报告总量与源数据；未知 token 字段不同于真 0",
         ("apps/desktop/src/app/usage-format.ts", "export function modelUsageRows"),
         ("apps/desktop/tests/model-usage-settings.test.tsx", "daily model aggregation preserves profiles, reported totals and source data")),
        ("K8", "用量设置展示三指标与平铺模型表，无成本/层级控件；未报告显示破折号并有完整性说明",
         ("apps/web/src/UsagePage.tsx", "export function"),
         ("apps/desktop/tests/model-usage-settings.test.tsx", "usage settings show three metrics and a flat model table without cost or hierarchy controls")),
        ("K9", "用量 API 请求部署统计（不按项目过滤、不带汇率）；切换周期忽略迟到应答、缓存绘制",
         ("apps/web/src/UsagePage.tsx", "export function UsagePage"),
         ("apps/desktop/tests/model-usage-settings.test.tsx", "the usage API requests deployment statistics without project filtering or exchange rates")),
        ("K10", "用量页：缺失 token 字段省略不显示为未报告，紧凑计数不向上进单位，日期预设取最新",
         ("apps/web/src/UsagePage.tsx", "export function UsagePage"),
         ("apps/web/tests/UsagePage.test.tsx", "USG-011 usage formatting omits missing token fields instead of unreported")),
    ]),
    ("L", "安装版 Evolve 运行时门槛、初始化与修复", [
        ("L1", "运行时状态机 not_initialized/installing/ready/error 与 canInitialize",
         ("services/launcher/src/evolve-runtime.ts", "export interface EvolveRuntimeStatus"),
         ("services/launcher/src/evolve-runtime.test.ts", "restore is zero-download; explicit init starts owned socket with auth, no inherited model credential, then stops")),
        ("L2", "安装：发布版本与冻结运行时锁精确校验、校验和验证",
         ("services/launcher/src/evolve-install.ts", "MAX_INSTALL_BYTES"),
         ("services/launcher/src/evolve-install.test.ts", "release identity and frozen runtime lock are exact and checksum verified")),
        ("L3", "安装失败：截断/超限/HTTP 错误/同大小校验不符不提升并允许重试",
         ("services/launcher/src/evolve-install.ts", "export const EXTRACT_EVOLVE"),
         ("services/launcher/src/evolve-install.test.ts", "truncated, oversized, HTTP-error and same-sized checksum-mismatch archives fail without promotion and permit retry")),
        ("L4", "每安装令牌：并发下私有权限恢复、不联网、拒绝跟随托管目录/令牌软链",
         ("services/launcher/src/evolve-install.ts", "MARKER"),
         ("services/launcher/src/evolve-install.test.ts", "installed runtime restores one per-install token under concurrency with private permissions and no network")),
        ("L5", "归档解包安全：仅提取正规 Evolve 源文件，拒绝路径穿越/绝对路径/反斜杠/链接/特殊文件/超限",
         ("services/launcher/src/evolve-archive.test.ts", "only regular Evolve source is extracted to the interpreter site directory"),
         ("services/launcher/src/evolve-archive.test.ts", "only regular Evolve source is extracted to the interpreter site directory")),
        ("L6", "冻结依赖清单 EVOLVE_REQUIREMENTS 与锁文件导出一致",
         ("services/launcher/src/evolve-lock.ts", "EVOLVE_REQUIREMENTS"),
         ("services/launcher/src/evolve-install.test.ts", "offline frozen dependency export matches the shipped lock byte for byte")),
        ("L7", "启动/认证/健康检查超时与失败可重试；意外退出清除端点；显式重试恢复",
         ("services/launcher/src/evolve-runtime.ts", "export interface EvolveRuntimeIo"),
         ("services/launcher/src/evolve-runtime.test.ts", "unexpected child exit clears its endpoint; explicit retry restores it")),
        ("L8", "关闭期间初始化不发布迟到安装；就绪期间退出不重发死子进程",
         ("services/launcher/src/evolve-runtime.ts", "class EvolveRuntime"),
         ("services/launcher/src/evolve-runtime.test.ts", "shutdown during initialization cannot publish or spawn a late installation")),
        ("L9", "受管边车只接收候选/日志设置与源码预置设置，不继承模型凭证",
         ("services/launcher/src/evolve-runtime.ts", "evolveStartupTimeoutMs"),
         ("services/launcher/src/evolve-runtime.test.ts", "owned sidecars receive documented candidate/log settings, with source-only provisioning settings and no model secrets")),
        ("L10", "源码/容器栈桥接与私有控制面生命周期（同一套 socket/凭证/启停）",
         ("services/launcher/src/source-evolve.ts", "export async function startSourceEvolve"),
         ("services/launcher/src/source-evolve.test.ts", "explicit source runtime uses the same owned socket, private credential and control lifecycle")),
        ("L11", "源码栈 CLI 就绪原子化与 SIGTERM 停止控制面与边车",
         ("services/launcher/src/source-evolve.ts", "startSourceEvolve"),
         ("services/launcher/src/source-evolve.test.ts", "source-stack CLI readiness is atomic and SIGTERM stops both control and owned sidecar")),
    ]),
]

ERRORS: list[str] = []

def resolve_anchor(repo: Path, rel: str, anchor: str) -> tuple[int, str]:
    path = repo / rel
    if not path.is_file():
        ERRORS.append(f"source file missing: {rel}")
        return 0, ""
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    for i, line in enumerate(lines, 1):
        if anchor in line:
            return i, line.strip()[:140]
    ERRORS.append(f"anchor not found in {rel}: {anchor!r}")
    return 0, ""


def check_test(repo: Path, rel: str, name: str) -> None:
    path = repo / rel
    if not path.is_file():
        ERRORS.append(f"test file missing: {rel}")
        return
    text = path.read_text(encoding="utf-8", errors="replace")
    if name not in text:
        ERRORS.append(f"test name not found in {rel}: {name!r}")


def build(repo: Path) -> list[dict]:
    seen_ids: set[str] = set()
    seen_desc: dict[str, str] = {}
    items: list[dict] = []
    for letter, title, rows in GROUPS:
        for index, (fid, desc, source, test) in enumerate(rows, 1):
            want = f"{letter}{index}"
            if fid != want:
                raise SystemExit(f"编号不连续: {fid} != {want}")
            if fid in seen_ids:
                raise SystemExit(f"编号重复: {fid}")
            seen_ids.add(fid)
            if desc in seen_desc:
                raise SystemExit(f"描述重复: {desc!r} ({seen_desc[desc]}, {fid})")
            seen_desc[desc] = fid
            rel, anchor = source
            line, text = resolve_anchor(repo, rel, anchor)
            test_entry = None
            if test:
                tfile, tname = test
                check_test(repo, tfile, tname)
                test_entry = {"file": tfile, "name": tname}
            items.append({
                "id": fid, "group": letter, "group_title": title,
                "description": desc,
                "source": {"file": rel, "line": line, "anchor": anchor, "line_text": text},
                "test": test_entry,
            })
    return items


def write_outputs(items: list[dict], repo: Path) -> None:
    data = {
        "versions": VERSIONS,
        "upstream_repo": str(repo),
        "groups": [{"id": l, "title": t, "count": sum(1 for i in items if i["group"] == l)} for l, t, _ in GROUPS],
        "items": items,
    }
    (HERE / "evolve_features.json").write_text(
        json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    lines = [
        "# Evolve 原版功能清单",
        "",
        f"- 原版 SD 提交：`{VERSIONS['upstream']}`（{repo}）",
        f"- 插件基线：`{VERSIONS['plugin']}`",
        f"- 宿主：WorkSwarm `{VERSIONS['work_swarm']}`",
        f"- 共 {len(items)} 项，{len(GROUPS)} 组；由 `design/build_inventory.py` 生成。",
        "",
        "| 编号 | 功能 | 原版出处 | 原版测试用例 |",
        "| --- | --- | --- | --- |",
    ]
    for it in items:
        s = it["source"]
        t = it["test"]
        test_text = f"`{t['name']}`（{t['file']}）" if t else "—（无直接单测）"
        lines.append(f"| {it['id']} | {it['description']} | `{s['file']}:{s['line']}` | {test_text} |")
    (HERE / "evolve_features.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", type=Path, default=DEFAULT_REPO)
    ap.add_argument("--sample", type=int, default=5)
    ap.add_argument("--no-write", action="store_true")
    args = ap.parse_args()
    items = build(args.repo)
    if ERRORS:
        print(f"{len(ERRORS)} errors:", file=sys.stderr)
        for e in ERRORS:
            print("  " + e, file=sys.stderr)
        return 1
    if not args.no_write:
        write_outputs(items, args.repo)
    print(f"OK: {len(items)} items in {len(GROUPS)} groups")
    for letter, title, rows in GROUPS:
        print(f"  {letter} {title}: {len(rows)}")
    no_test = [i["id"] for i in items if not i["test"]]
    print(f"无直接单测: {no_test or '无'}")
    if args.sample:
        rng = random.Random()
        picks = rng.sample(items, min(args.sample, len(items)))
        print(f"随机抽 {len(picks)} 项回原版核对：")
        for it in picks:
            s = it["source"]
            print(f"  {it['id']} {s['file']}:{s['line']} | {s['line_text']}")
            if it["test"]:
                print(f"      test: {it['test']['file']} :: {it['test']['name']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
