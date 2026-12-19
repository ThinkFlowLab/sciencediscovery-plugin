"""Inventory upstream Desktop CI without launching a model, runner or browser.

Run after the upstream checkout has installed its CI dependencies, built the
workspace packages and linked test/sync-e2e.mjs. Collection writes only to a
temporary directory. The output is a fresh baseline, never a test result.
"""
import argparse
import csv
import json
import os
from pathlib import Path
import subprocess
import tempfile

REVISION = "a9c6b3c404a31e07f565060b6f34fed5725d3d48"
BASE = f"https://github.com/openJiuwen-ai/sciencediscovery/blob/{REVISION}/"
PROFILES = {"merge": "L3", "daily": "L4", "release": "L5"}
SLICES = ("main", "skills", "git")


def require(condition, msg):
    if not condition:
        raise ValueError(msg)


def collect(root, work):
    def run(*cmd, **extra):
        env = dict(os.environ, CI="1", PLAYWRIGHT_GREP="", **extra)
        for key in ("CI_ALLOW_REAL", "CI_REAL_CASE_FILTER", "CI_BIOMNI_CASE_FILTER",
                    "CI_DESKTOP_SYSTEM_SLICE", "CI_DESKTOP_FILE", "CI_DESKTOP_GREP",
                    "E2E_LLM_TOKEN", "E2E_API_TOKEN", "CI_RESULT_FILE"):
            if key not in extra:
                env.pop(key, None)
        return subprocess.check_output(cmd, env=env, cwd=root, text=True)

    require(run("git", "rev-parse", "HEAD").strip() == REVISION, "Wrong upstream revision")
    require(not run("git", "status", "--porcelain", "--", ".ci", "test",
                    "apps/desktop/e2e", "apps/desktop/e2e-real", ".github/workflows"),
            "Upstream CI or test sources changed")
    for profile in PROFILES:
        for backend, prefix in (("jiuwenswarm", ""), ("hyperbot", "default-")):
            destination = work / (prefix + profile)
            opts = dict(CI_PROFILE=profile, CI_E2E_BACKEND=backend)
            run("node", ".ci/run-real-e2e.mjs", "plan", str(destination), **opts)
            run("node", ".ci/real-matrix.mjs", str(destination / "plan.json"),
                GITHUB_OUTPUT=str(destination / "matrix"), **opts)

    def listing(name, config, *args, **env):
        raw = run("node", ".e2e/node_modules/playwright/cli.js", "test", "--config",
                  f"apps/desktop/{config}.config.ts", *args, "--list", "--reporter=json", **env)
        (work / (name + ".json")).write_text(raw, encoding="utf-8")

    listing("smoke", "e2e-real/playwright", "--grep", "@desktop-smoke")
    pattern = r"(?:^|[\\/])(?!system-)[^\\/]+\.spec\.ts$"
    listing("mocked", "e2e/playwright", pattern)
    listing("ui-st", "e2e/playwright", "--grep", "@ui-st", pattern)
    for name in SLICES:
        listing("system-" + name, "e2e/system", CI_DESKTOP_SYSTEM_SLICE=name)


def specs(suite, parents=()):
    for spec in suite.get("specs", []):
        for test in spec["tests"]:
            yield (test["projectName"] + ":" + spec["id"], spec,
                   " / ".join((*parents, spec["title"])))
    for child in suite.get("suites", []):
        yield from specs(child, (*parents, child["title"]))


def inventory(work):
    def read(path):
        return json.loads((work / path).read_text(encoding="utf-8"))

    rows = {}

    def add(uid, lane, first, title, path, tags, line=None):
        require(uid not in rows, f"Duplicate test: {uid}")
        rows[uid] = [lane, first, title, path, BASE + path + (f"#L{line}" if line else ""),
                     uid, " ".join(tags), "待验收", "", ""]

    previous = set()
    for profile, tier in PROFILES.items():
        plan = read(profile + "/plan.json")
        other = read("default-" + profile + "/plan.json")
        for doc, backend in ((plan, "jiuwenswarm"), (other, "hyperbot")):
            require(doc["revision"] == REVISION and doc["profile"] == profile
                    and doc["execution"]["backend"] == backend, "Wrong plan provenance")
        current = {e["id"] for e in plan["entries"]}
        require(previous <= current and len(current) == len(plan["entries"]), "Invalid cumulative plan")
        require(current == {e["id"] for e in other["entries"]}, "Backend selection differs")
        for e in plan["entries"]:
            if e["id"] not in previous:
                add(e["id"], "real", tier, " / ".join(e["desktopTitle"][2:]), e["source"], e["tags"])
        previous = current

    def listing(name):
        report = read(name + ".json")
        require(not report.get("errors"), "Collection failed: " + name)
        return list(specs(report))

    ui = {i for i, _, _ in listing("ui-st")}
    for lane in ("smoke", "mocked", *("system-" + s for s in SLICES)):
        for uid, spec, title in listing(lane):
            directory = "e2e-real" if lane == "smoke" else "e2e"
            first = "仅 merge" if lane == "smoke" else "按变更选择或全量"
            if uid in ui:
                first += "，另跑 UI-ST"
            add(uid, lane, first, title, f"apps/desktop/{directory}/" + spec["file"],
                spec["tags"], spec["line"])
    require(ui <= {i for i, row in rows.items() if row[0] == "mocked"}, "UI-ST not a subset")
    return list(rows.values())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("upstream", type=Path)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as name:
        collect(args.upstream.resolve(), Path(name))
        rows = inventory(Path(name))
    with args.destination.open("x", encoding="utf-8-sig", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["通道", "首次进入或触发", "原版标题", "原版文件", "源码", "用例标识",
                         "标签", "插件状态", "候选包 SHA256", "证据或阻塞原因"])
        writer.writerows(rows)
    print(f"{len(rows)} distinct planned cases. No tests executed.")


if __name__ == "__main__":
    main()
