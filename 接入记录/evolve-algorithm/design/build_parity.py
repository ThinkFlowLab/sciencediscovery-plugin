#!/usr/bin/env python3
"""Fill plugin status/judgment for the Evolve algorithm inventory."""
import json
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PLUGIN = Path("/home/administrator/workspace/agent/dev/sciencediscovery-plugin-worktrees/evolve-algorithm/extensions/science-discovery/package/plugins/research")
VALID = {"一致", "等价", "可直接补齐", "依赖宿主", "不适用"}

# id -> (judgment, plugin location, note, plan_c)
DATA = {
    "A1": ("可直接补齐", "engines.py:12", "load 只硬编码 puct/openevolve，没有注册表，新增算法需改核心", "c1"),
    "A2": ("可直接补齐", "engines.py:12", "无算法白名单/注册表；命令与工具各自硬编码两种算法", "c1"),
    "A3": ("可直接补齐", "engines.py:12", "无 era 别名，旧值加载失败", "c1"),
    "A4": ("一致", "experiment.py:428", "preferred_algorithm 缺省返回 puct", ""),
    "A5": ("可直接补齐", "engines.py:20", "engines.load 抛 ValueError('Unsupported algorithm')；工具/命令/设计不统一拒绝，未知 --algorithm 会被当任务文本", "c2"),
    "A6": ("不适用", "engines.py:12", "插件没有独立 engine 字段，引擎由算法注册项决定，不存在 engine/algorithm 双字段", ""),
    "A7": ("可直接补齐", "runtime_server.py:130", "engine_status 只按传入算法检查；setup_sd 自检固定两种算法", "c1"),
    "A8": ("一致", "experiment.py:302", "实验 job/design 记录 algorithm，状态与回放可核对", ""),
    "B1": ("可直接补齐", "agent_tools.py:100", "create_evolve_run 参数 schema 硬编码 enum ['puct','openevolve']", "c2"),
    "B2": ("可直接补齐", "experiment.py:424", "无 era/别名归一化", "c1"),
    "B3": ("一致", "programs.py:40", "EXTENDED puct=96_000、openevolve=128_000，静默 16_000 与原版一致", ""),
    "B4": ("一致", "programs.py:80", "programs.budget 用 EXTENDED 或 16_000，按算法区分", ""),
    "C1": ("可直接补齐", "experiment.py:38", "命令正则只识别 --algorithm puct|openevolve，未知算法不被识别为标志", "c2"),
    "C2": ("可直接补齐", "experiment.py:38", "命令解析硬编码两种算法并写死 to lower", "c2"),
    "C3": ("不适用", "", "插件环境没有 Electron 桌面命令组装层，用户在宿主输入框直接发送文本命令", ""),
    "C4": ("不适用", "", "同上，桌面命令辅助函数不在插件环境", ""),
    "C5": ("等价", "prompt_sd.py:74", "插件在 STAGES['evolve'] 要求先核对可测目标、基线、评分、算法和预算；算法说明由面板和工具参数给出，不随插件分发原版技能文档", ""),
    "D1": ("一致", "experiment.py:428", "未指定算法时默认 puct", ""),
    "D2": ("可直接补齐", "extension.py:386", "composer 菜单硬编码 [('puct','PUCT'),('openevolve','OpenEvolve')]；面板只显示当前算法名，无已注册算法说明/参数提示", "c3"),
    "D3": ("可直接补齐", "extension.py:1643", "Evolve 面板只显示算法名和检查点，不展示注册算法说明与单次调用上限", "c3"),
    "D4": ("一致", "experiment.py:1272", "experiment.algorithm 按算法名显示标签，面板 tag 显示", ""),
    "E1": ("可直接补齐", "", "原版用例作为插件 c2/c4 测试参照；插件需对未知算法明确拒绝且不创建任务", "c2"),
    "E2": ("不适用", "", "插件无 engine 字段，无对应测试", ""),
    "E3": ("可直接补齐", "", "原版命令标志读写用例作为插件 c2 命令解析测试参照", "c2"),
    "E4": ("可直接补齐", "", "原版预算上限用例作为插件 c1/c3 测试参照", "c1"),
    "E5": ("不适用", "", "桌面命令解析不在插件环境，命令解析由 experiment.command 承接（见 C1）", ""),
}

def main():
    inv = json.loads((ROOT / "evolve_algorithm_features.json").read_text(encoding="utf-8"))
    items = inv["items"]
    ids = {it["id"] for it in items}
    assert ids == set(DATA), (ids ^ set(DATA))
    counts = Counter(v[0] for v in DATA.values())
    assert set(counts) <= VALID
    out = []
    for it in items:
        j, loc, note, plan = DATA[it["id"]]
        if loc:
            f, line = loc.rsplit(":", 1)
            p = PLUGIN / f
            assert p.is_file(), f"plugin file missing {f}"
            lines = p.read_text(encoding="utf-8").splitlines()
            assert 1 <= int(line) <= len(lines), f"line out of range {loc}"
        out.append({**it, "judgment": j, "plugin_location": loc, "note": note, "plan": plan})
    payload = {
        "upstream_commit": inv["upstream"]["commit"],
        "plugin_baseline": "bc1e375 (0.9.244)",
        "counts": dict(counts),
        "items": out,
    }
    (ROOT / "evolve_algorithm_parity.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    md = [
        "# Evolve 算法插件 - 能力对照表（阶段 2）",
        "",
        f"- 原版 SD `{inv['upstream']['commit']}`；插件基线 `bc1e375`（0.9.244）；共 {len(out)} 项",
        "- 判断：" + "、".join(f"{k} {v}" for k, v in sorted(counts.items())),
        "",
        "| 编号 | 功能点 | 判断 | 插件现状（源码位置） | 说明 | 开发项 |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for x in out:
        md.append(f"| {x['id']} | {x['description']} | {x['judgment']} | {('`'+x['plugin_location']+'`') if x['plugin_location'] else '—'} | {x['note']} | {x['plan'] or '—'} |")
    (ROOT / "evolve_algorithm_parity.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    print("ok", dict(counts))

if __name__ == "__main__":
    main()
