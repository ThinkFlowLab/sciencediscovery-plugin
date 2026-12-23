#!/usr/bin/env python3
"""校验 Evolve 真机验收证据 JSON 与截图目录。

用法：
  python3 check_evidence.py <证据.json> [--screenshots <截图目录>] [--allow-pending]

校验：
  - 8 条用例编号齐全且不重复；
  - 每条用例 status 在允许的取值内；
  - 状态为「通过」的用例，每个 evidence 文件必须在截图目录存在；
  - 模板模式（--allow-pending）允许状态为「待验证」且文件缺失。
退出码 0 表示校验通过。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ALLOWED = {"通过", "已开发，真机未验证", "已开发，有缺陷", "已开发，界面入口未做", "等宿主开放接口", "待验证"}
CASES = {
    "E2E-EVOLVE-01", "E2E-EVOLVE-02", "E2E-EVOLVE-03", "E2E-EVOLVE-04",
    "E2E-USAGE-01", "E2E-TRAJ-01", "PLG-EVOLVE-MEM-01", "PLG-EVOLVE-ALG-01",
}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("evidence", type=Path)
    ap.add_argument("--screenshots", type=Path, default=None)
    ap.add_argument("--allow-pending", action="store_true")
    args = ap.parse_args()
    errors = []
    data = json.loads(args.evidence.read_text(encoding="utf-8"))
    cases = data.get("cases")
    if not isinstance(cases, list):
        print("cases 缺失或不是列表", file=sys.stderr)
        return 1
    ids = [c.get("id") for c in cases if isinstance(c, dict)]
    if len(ids) != len(set(ids)):
        errors.append("用例编号重复")
    if set(ids) != CASES:
        errors.append("用例编号不齐：" + ", ".join(sorted(CASES ^ set(ids))))
    for case in cases:
        cid = case.get("id")
        status = case.get("status")
        if status not in ALLOWED:
            errors.append(f"{cid} 非法状态 {status!r}")
        if status == "待验证" and not args.allow_pending:
            errors.append(f"{cid} 仍未填写真机结果")
        files = [e.get("file") for e in case.get("evidence", []) if isinstance(e, dict)]
        if not files:
            errors.append(f"{cid} 缺少证据清单")
        if status == "通过" and args.screenshots is not None:
            for name in files:
                if not (args.screenshots / name).is_file():
                    errors.append(f"{cid} 缺少截图 {name}")
    if errors:
        print(f"{len(errors)} errors:", file=sys.stderr)
        for err in errors:
            print("  " + err, file=sys.stderr)
        return 1
    print(f"OK: {len(cases)} cases, statuses: " +
          ", ".join(f"{c['id']}={c['status']}" for c in cases))
    return 0


if __name__ == "__main__":
    sys.exit(main())
