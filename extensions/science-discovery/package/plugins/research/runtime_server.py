"""Private MCP jobs. Only prepared, single-use tickets can enter the SD engines."""

import asyncio, base64, json, re, sys, threading, time, secrets
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from mcp.server.fastmcp import FastMCP

try:
    from . import engines, experiment, ideas, memory, programs, setup_sd
except ImportError:  # executed as a script inside the installed research package
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from research import engines, experiment, ideas, memory, programs, setup_sd

SERVER = FastMCP("sdresearch")
jobs = {}
finished_jobs = {}
_MAX_EVENT_BUFFER = 4096
_FINISHED_TTL_SECONDS = 900.0
_MAX_FINISHED_JOBS = 16


def consume(ticket, kind):
    if not re.fullmatch(r"[a-f0-9]{48}", ticket):
        raise ValueError("Invalid job ticket")
    path = setup_sd.STATE_DIR / "jobs" / engines.VERSION / ticket
    if not path.is_file() or path.is_symlink() or path.stat().st_size > 8 * 1024**2:
        raise ValueError("Missing or expired job")
    raw = path.read_bytes()
    path.unlink()
    record = json.loads(raw)
    if (record.get("version") != engines.VERSION or record["kind"] != kind
            or record["expires"] < time.time()):
        raise ValueError("Invalid permission")
    return record["payload"]


class Run:
    def __init__(self):
        self.model_timeout = 120
        self.stop = threading.Event()
        self.pending = {}
        self.workers = 1
        self.progress = []
        self.events = []
        self.seq = 0
        self.pulse = asyncio.Event()
        self.last = time.monotonic()

    def push(self, item, *, replace=False):
        """Append one sequenced progress record for reconnects and UI."""
        self.seq += 1
        record = dict(item)
        record["seq"] = self.seq
        self.events.append(record)
        if len(self.events) > _MAX_EVENT_BUFFER:
            del self.events[:-_MAX_EVENT_BUFFER]
        if replace:
            self.progress = [record]
        else:
            self.progress.append(record)
        self.pulse.set()

    async def invoke(self, messages):
        if self.stop.is_set():
            raise InterruptedError
        ref = secrets.token_hex(12)
        future = asyncio.get_running_loop().create_future()
        self.pending[ref] = (future, messages)
        self.pulse.set()
        try:
            ans = await asyncio.wait_for(future, self.model_timeout + 18)
            if ans.get("oversized") is True:
                raise programs.OversizedCandidate("候选代码超过 12,000 字节。")
            if ans.get("budgetExhausted") is True:
                raise programs.BudgetExhausted("剩余预算不足一次完整生成。")
            return SimpleNamespace(
                content=ans["content"],
                usage_metadata=dict(total_tokens=ans.get("tokens")),
            )
        finally:
            self.pending.pop(ref, None)

    async def work(self, kind, data):
        try:
            limits = programs.budget(data.get("plan", {}))
            self.model_timeout = limits["modelTimeoutSeconds"]
            plan = data.get("plan", {})
            if plan.get("kind") == "program" and not plan.get("local"):
                self.workers = programs.parallelism(plan["rounds"], plan.get("workers", 1))
            async with asyncio.timeout(limits["timeoutSeconds"] + 20):
                if kind == "idea_tree_run":
                    state = data["record"]

                    def notify(s, calls):
                        item = dict(phase=s["phase"], nodes=len(s["nodes"]), calls=calls)
                        # Send the last complete stage with the prompt, before waiting for
                        # a potentially long model response. No credentials in the record.
                        if s.get("batch"):
                            item["checkpoint"] = ideas.partial(s, calls)
                        self.push(item, replace=True)

                    calls = await ideas.run(state, self, notify, self.stop)
                    state["runtimeVersion"] = engines.VERSION
                    return dict(record=state, calls=calls)

                async def emit(n):
                    item = {k: v for k, v in n.items() if k != "text"}
                    if plan["kind"] == "program" and n.get("index") and n.get("text"):
                        item["programSource"] = n["text"]
                    self.push(item)

                plan = data["plan"]
                blocks = data.get("blocks")
                if plan["kind"] == "codec":
                    blocks = [base64.b64decode(t) for t in blocks]
                result = await experiment.execute(
                    plan, blocks, emit, self.stop, model=self
                )
                return dict(result, runtimeVersion=engines.VERSION)
        finally:
            self.pulse.set()

    async def expire(self, key):
        while key in jobs:
            await asyncio.sleep(10)
            if time.monotonic() - self.last > self.model_timeout + 35:
                self.stop.set()
                self.task.cancel()
                jobs.pop(key, None)
                return


def launch(ticket, kind):
    if len(jobs) >= 6:
        raise RuntimeError("Too many active runs")
    data = consume(ticket, kind)
    key = secrets.token_hex(24)
    run = jobs[key] = Run()
    run.task = asyncio.create_task(run.work(kind, data))
    run.reaper = asyncio.create_task(run.expire(key))
    return dict(job=key, status="running", runtimeVersion=engines.VERSION)


@SERVER.tool()
async def engine_status(algorithm: str = "puct") -> dict[str, Any]:
    """Check the selected engine before authorizing an experiment. No job is created."""
    try:
        if algorithm == "runtime":
            return dict(version=engines.VERSION, algorithm=algorithm, ready=True)
        if algorithm == "idea-tree":
            ideas.effective_settings(ideas.config({}))
        else:
            await asyncio.to_thread(engines.load, algorithm)
    except ModuleNotFoundError as exc:
        return dict(version=engines.VERSION, error=engines.diagnosis(exc))
    except ValueError as exc:
        return dict(version=engines.VERSION, algorithm=algorithm, ready=False, error=str(exc))
    return dict(version=engines.VERSION, algorithm=algorithm, ready=True)


@SERVER.tool()
async def evolve_run(ticket: str) -> dict[str, Any]:
    """Start an approved SD Evolve job. Ticket comes from the current WorkSwarm session."""
    return launch(ticket, "evolve_run")


@SERVER.tool()
async def idea_tree_run(ticket: str) -> dict[str, Any]:
    """Run a confirmed round of Idea Tree, using the session model via task_step."""
    return launch(ticket, "idea_tree_run")


@SERVER.tool()
async def evolve_probe(ticket: str) -> dict[str, Any]:
    """Measure the approved baseline and reject a non-discriminating evaluator."""
    payload = consume(ticket, "evolve_probe")
    try:
        result = await asyncio.to_thread(programs.probe, payload["plan"], payload["data"])
        return dict(result, runtimeVersion=engines.VERSION)
    except programs.ExperimentError as e:
        return dict(error=str(e))


@SERVER.tool()
async def python_run(ticket: str) -> dict[str, Any]:
    """Run a user-confirmed numeric calculation in an isolated child."""
    try:
        from . import computation
    except ImportError:
        from research import computation

    payload = consume(ticket, "python_run")
    try:
        result = await asyncio.to_thread(computation.run, payload["code"])
        return dict(result, runtimeVersion=engines.VERSION)
    except ValueError as exc:
        return dict(error=str(exc))


@SERVER.tool()
async def memory_graph(ticket: str) -> dict[str, Any]:
    """Build the SD property graph for a single WorkSwarm-approved snapshot."""
    result = memory.project(consume(ticket, "memory_graph"))
    return dict(result, runtimeVersion=engines.VERSION)


def _store_finished(job, core, events):
    now = time.monotonic()
    for key in [k for k, value in finished_jobs.items() if value[0] <= now]:
        finished_jobs.pop(key, None)
    while len(finished_jobs) >= _MAX_FINISHED_JOBS:
        finished_jobs.pop(next(iter(finished_jobs)), None)
    finished_jobs[job] = (now + _FINISHED_TTL_SECONDS, dict(core), list(events))


@SERVER.tool()
async def task_step(
    job: str, replies: dict[str, Any] | None = None, cancel: bool = False,
    since: int | None = None,
) -> dict[str, Any]:
    """Poll progress, supply outstanding host model answers, or cancel the job.

    ``since`` asks for records with a larger sequence number; omitting it keeps
    the legacy drain-once behaviour for older callers.
    """
    if since is not None and (isinstance(since, bool) or not isinstance(since, int) or since < 0):
        return dict(status="failed", progress=[], error="无效的事件序号。")
    run = jobs.get(job)
    if run is None:
        cached = finished_jobs.get(job)
        if cached and cached[0] > time.monotonic():
            core, events = cached[1], cached[2]
            progress = [e for e in events if e["seq"] > since] if since is not None else []
            return dict(core, progress=progress)
        finished_jobs.pop(job, None)
        return dict(status="failed", progress=[],
                    error="任务已过期或服务已重启，未收到最终结果。")
    run.last = time.monotonic()
    if cancel:
        run.stop.set()
        for future, _ in list(run.pending.values()):
            if not future.done():
                future.set_exception(InterruptedError())
    for key, item in (replies or {}).items():
        if key in run.pending and not run.pending[key][0].done():
            run.pending[key][0].set_result(item)
    if not run.task.done() and not run.pulse.is_set():
        try:
            await asyncio.wait_for(run.pulse.wait(), 0.32)
        except TimeoutError:
            pass
    # Coalesce simultaneous proposals before the client waits for model
    # responses. Never block a partial batch on a skipped or failed worker.
    if run.workers > 1 and not cancel:
        deadline = time.monotonic() + 0.25
        while 0 < sum(not f.done() for f, _ in run.pending.values()) < run.workers:
            run.pulse.clear()
            try:
                await asyncio.wait_for(run.pulse.wait(), max(0, deadline - time.monotonic()))
            except TimeoutError:
                break
    run.pulse.clear()
    legacy, run.progress = run.progress, []
    if since is not None:
        progress = [e for e in run.events if e["seq"] > since]
    else:
        progress = legacy
    if run.task.done():
        jobs.pop(job, None)
        reaper = getattr(run, "reaper", None)
        if reaper is not None:
            reaper.cancel()
        try:
            core = dict(status="done", result=run.task.result())
        except ModuleNotFoundError as exc:
            core = dict(status="failed", error=engines.diagnosis(exc))
        except programs.ExperimentError as exc:
            core = dict(status="failed", error=str(exc))
        except (Exception, asyncio.CancelledError) as exc:
            core = dict(
                status="failed",
                error="任务已停止"
                if run.stop.is_set()
                else "SD 执行失败 · " + type(exc).__name__,
            )
        _store_finished(job, core, run.events)
        return dict(core, progress=progress)
    return dict(
        status="running",
        progress=progress,
        requests={k: m for k, (f, m) in run.pending.items() if not f.done()},
    )


if __name__ == "__main__":
    SERVER.run(transport="stdio")
