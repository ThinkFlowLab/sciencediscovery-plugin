#!/usr/bin/env python3
"""Generate and validate the original SD Evolve algorithm inventory.

Checks: unique ids, continuous numbering per group, unique descriptions,
source anchors exist, and referenced upstream tests exist.
"""
import json
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SD = Path("/home/administrator/workspace/agent/dev/sciencediscovery_github")
SD_REV = "3847d728a"

ITEMS = [
    ("A1", "A", "ENGINES 字典注册 puct、era、openevolve、stub 四个引擎", "services/evolve/src/sciencediscovery_evolve/server.py", "ENGINES: dict[str, Engine]", ""),
    ("A2", "A", "_ALGORITHMS 白名单为 puct、era、openevolve", "services/evolve/src/sciencediscovery_evolve/server.py", "_ALGORITHMS = ", ""),
    ("A3", "A", "保留 era 作为 PUCT 的历史别名，旧 run 仍可读取", "services/evolve/src/sciencediscovery_evolve/server.py", '"era": PuctEngine()', ""),
    ("A4", "A", "RunRequest.algorithm 缺省为 puct", "services/evolve/src/sciencediscovery_evolve/server.py", 'algorithm: str = "puct"', ""),
    ("A5", "A", "start_run 拒绝白名单外算法：400 unknown_algorithm 且不启动 run", "services/evolve/src/sciencediscovery_evolve/server.py", "if request.algorithm not in _ALGORITHMS:", "services/evolve/tests/test_server.py::test_an_unknown_algorithm_is_refused"),
    ("A6", "A", "start_run 拒绝未知 engine：400 unknown_engine", "services/evolve/src/sciencediscovery_evolve/server.py", "engine = ENGINES.get(request.engine)", "services/evolve/tests/test_server.py::test_an_unknown_engine_is_refused"),
    ("A7", "A", "健康检查返回可用 engine 列表", "services/evolve/src/sciencediscovery_evolve/server.py", '"engine": ",".join(sorted(ENGINES))', ""),
    ("A8", "A", "启动 run 日志记录 engine 与 algorithm", "services/evolve/src/sciencediscovery_evolve/server.py", "engine=%s algorithm=%s", ""),
    ("B1", "B", "EvolveAlgorithm 类型限定为 puct 或 openevolve", "packages/schema/src/evolution.ts", 'export type EvolveAlgorithm = "puct" | "openevolve"', ""),
    ("B2", "B", "读路径把未知或 era 归一化为 puct", "packages/schema/src/evolution.ts", "export function evolveAlgorithm(raw: unknown): EvolveAlgorithm", ""),
    ("B3", "B", "按算法区分每次模型调用 token 上限（PUCT 96k，OpenEvolve 128k，关闭思考 16k）", "packages/schema/src/evolve-budget.ts", "export function evolvePerCallCeiling", "packages/schema/src/evolve-budget.test.ts::evolvePerCallCeiling"),
    ("B4", "B", "EVOLVE_THINKING_CEILINGS 按算法列出思考开启上限", "packages/schema/src/evolve-budget.ts", "export const EVOLVE_THINKING_CEILINGS", "packages/schema/src/evolve-budget.test.ts::EVOLVE_THINKING_CEILINGS"),
    ("C1", "C", "/evolve-design 命令解析 --algorithm puct|openevolve 标志", "packages/schema/src/evolve-direction.ts", "const ALGORITHM_FLAG", "packages/schema/src/evolve-direction.test.ts::evolve command helpers"),
    ("C2", "C", "读取与改写命令中的算法标志且不吞掉任务文本", "packages/schema/src/evolve-direction.ts", "export function withEvolveAlgorithm", "packages/schema/src/evolve-direction.test.ts::evolve command helpers"),
    ("C3", "C", "桌面端命令前导标志解析 --algorithm", "apps/desktop/src/evolve/command.ts", "const LEADING_FLAGS", ""),
    ("C4", "C", "桌面端读取命令算法并生成 /evolve-design 命令", "apps/desktop/src/evolve/command.ts", "export function evolveCommandAlgorithm", "apps/desktop/tests/evolve-model.test.ts::evolveCommandAlgorithm"),
    ("C5", "C", "evolve-design 技能要求先确认算法（PUCT 或 OpenEvolve）再设计", "skills/evolve-design/SKILL.md", "**Algorithm first.**", ""),
    ("D1", "D", "创建对话框算法默认 PUCT", "apps/desktop/src/views/evolve/EvolveCreateDialog.tsx", "useState<EvolveAlgorithm>(initialAlgorithm", ""),
    ("D2", "D", "创建对话框提供算法选择芯片及说明卡片（label/tags/bullets）", "apps/desktop/src/views/evolve/EvolveCreateDialog.tsx", "evolve-create-algorithms", ""),
    ("D3", "D", "设计对话提示每次调用上限随算法与思考设置变化并写出数值", "apps/desktop/src/views/evolve/DirectionInput.tsx", "maxTokensPerCall: not settable", ""),
    ("D4", "D", "运行详情显示所选算法", "apps/desktop/src/views/evolve/EvolveDetail.tsx", "view.algorithm ?? run.algorithm", ""),
    ("E1", "E", "原版服务端未知算法拒绝用例", "services/evolve/tests/test_server.py", "def test_an_unknown_algorithm_is_refused", "services/evolve/tests/test_server.py::test_an_unknown_algorithm_is_refused"),
    ("E2", "E", "原版服务端未知 engine 拒绝用例", "services/evolve/tests/test_server.py", "def test_an_unknown_engine_is_refused", "services/evolve/tests/test_server.py::test_an_unknown_engine_is_refused"),
    ("E3", "E", "原版 schema 命令标志读写用例", "packages/schema/src/evolve-direction.test.ts", "readEvolveAlgorithm", "packages/schema/src/evolve-direction.test.ts::evolve command helpers"),
    ("E4", "E", "原版 schema 预算上限用例", "packages/schema/src/evolve-budget.test.ts", "evolvePerCallCeiling", "packages/schema/src/evolve-budget.test.ts::evolvePerCallCeiling"),
    ("E5", "E", "原版桌面命令算法解析用例", "apps/desktop/tests/evolve-model.test.ts", "evolveCommandAlgorithm", "apps/desktop/tests/evolve-model.test.ts::evolveCommandAlgorithm"),
]

def main():
    ids = [it[0] for it in ITEMS]
    assert len(ids) == len(set(ids)), "duplicate ids"
    groups = defaultdict(list)
    for it in ITEMS:
        groups[it[1]].append(it[0])
    for g, vals in groups.items():
        assert vals == [f"{g}{i}" for i in range(1, len(vals) + 1)], f"non-continuous group {g}"
    descs = [it[2] for it in ITEMS]
    assert len(descs) == len(set(descs)), "duplicate descriptions"
    for it in ITEMS:
        fid, g, desc, rel, anchor, test = it
        path = SD / rel
        assert path.is_file(), f"missing {rel}"
        text = path.read_text(encoding="utf-8", errors="ignore")
        assert anchor in text, f"anchor not found in {rel}: {anchor}"
        if test:
            tfile, tname = test.split("::", 1)
            tpath = SD / tfile
            assert tpath.is_file(), f"missing test {tfile}"
            assert tname in tpath.read_text(encoding="utf-8", errors="ignore"), f"test not found {test}"
    payload = {
        "upstream": {"repo": "openJiuwen-ai/sciencediscovery", "commit": SD_REV},
        "feature": "Evolve 算法插件（广实 #2566）",
        "total": len(ITEMS),
        "items": [
            {"id": i, "group": g, "description": d, "source": f"{rel}:{anchor}", "upstream_test": t}
            for i, g, d, rel, anchor, t in ITEMS
        ],
    }
    (ROOT / "evolve_algorithm_features.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    lines = [
        "# Evolve 算法插件 - 原版功能盘点（阶段 1）",
        "",
        f"- 原版 SD：`{SD_REV}`；共 {len(ITEMS)} 项；分组：" + "、".join(f"{g} {len(v)}" for g, v in sorted(groups.items())),
        "",
        "| 编号 | 分组 | 功能点 | 原版出处 | 原版测试用例 |",
        "| --- | --- | --- | --- | --- |",
    ]
    for i, g, d, rel, anchor, t in ITEMS:
        lines.append(f"| {i} | {g} | {d} | `{rel}`（`{anchor}`） | {('`'+t+'`') if t else '—'} |")
    (ROOT / "evolve_algorithm_features.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"ok: {len(ITEMS)} items, groups={dict(Counter(it[1] for it in ITEMS))}")

if __name__ == "__main__":
    main()
