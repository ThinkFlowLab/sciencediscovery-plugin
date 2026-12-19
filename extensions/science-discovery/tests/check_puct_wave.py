"""Offline PUCT regression with scripted replies and a real isolated evaluator.

Run with the experiment interpreter and an optional release ZIP path.
"""
from hashlib import sha256
from itertools import count
from pathlib import Path
import sys
import threading
import tempfile
import zipfile

root = Path(__file__).resolve().parents[1]


def main(programs):
    backend = programs.capability().backend
    plan = dict(kind="program", algorithm="puct", workers=2, rounds=8,
                model="fixture", objective="Minimize next-step error",
                files=["baseline.py", "evaluate.py"], metric="mae",
                direction="minimize", bounds=[0, 10])
    baseline = "def predict(series): return series[-1]"
    evaluator = (root / "examples/project/evaluate.py").read_text(encoding="utf-8")
    valid = "def predict(series): return 2 * series[-1] - series[-2]"
    plan.update(input="fixture", hashes=[sha256(s.encode()).hexdigest() for s in ("fixture", baseline, evaluator)])
    requests = count()
    calls = []

    def generate(prompt, instruction):
        attempt = next(requests)
        calls.append(attempt)
        if attempt >= 2:
            raise programs.BudgetExhausted
        code = valid if attempt == 0 else "def predict(series): raise ValueError()"
        return "```python\n" + code + "\n```"

    job = programs.run(plan, [baseline, evaluator], generate, lambda node: None, threading.Event())
    assert job["searchStatus"] == "budget_exhausted"
    assert job["calls"] == 2 and sorted(calls) == [0, 1, 2]
    assert len(job["nodes"]) == 2 and job["nodes"][1]["text"].strip() == valid
    assert job["test"][1] == 0 < job["test"][0]
    assert len([e for e in job["engineEvents"] if e["event"]["type"] == "expanded"]) == 2
    print(backend, job["searchStatus"], job["test"])


if __name__ == "__main__":
    if len(sys.argv) == 2:
        with tempfile.TemporaryDirectory() as work:
            with zipfile.ZipFile(sys.argv[1]) as archive:
                archive.extractall(work)
            sys.path.insert(0, str(Path(work) / "plugins"))
            from research import programs
            main(programs)
    else:
        sys.path.insert(0, str(root))
        from package.plugins.research import programs
        main(programs)
