"""Stable WorkSwarm stdio endpoint. Each release runs in its own isolated Python process."""

import asyncio
import hashlib
import json
import os
import re
import sys
import time
from contextlib import asynccontextmanager
from pathlib import Path

# Provisioning inserts PACKAGE_ROOT and SERVICE as fixed literals in the installed copy.
ENTRIES = {"sdresearch": "runtime_server.py", "sdliterature": "literature/server.py",
           "sdsources": "sources_server.py"}


def target(root, service, marker):
    """Never accept an executable, path or command from MCP arguments."""
    if marker.is_symlink() or marker.stat().st_size > 512:
        raise ValueError("Invalid release marker")
    version, expected = marker.read_text(encoding="utf-8").split()
    if not re.fullmatch(r"0\.9\.(?:0|[1-9][0-9]{0,4})", version):
        raise ValueError("Invalid release number")
    package = root / version / "plugins" / "research"
    script = package / ENTRIES[service]
    manifest = package / "manifest.json"
    if (script.resolve(strict=True) != script or manifest.resolve(strict=True) != manifest
            or hashlib.sha256(script.read_bytes()).hexdigest() != expected):
        raise ValueError("Unverified service")
    info = json.loads(manifest.read_text(encoding="utf-8"))["package"]
    if info["id"] != "science.discovery.research" or info["version"] != version:
        raise ValueError("Mismatched service package")
    return script


PUBLIC_ENV_KEYS = ("SSL_CERT_FILE", "HTTPS_PROXY", "HTTP_PROXY", "NO_PROXY")


def service_env(environ, runtime=False):
    """Forward only public TLS/proxy settings; never credentialed proxy values.

    Mirrors setup_sd.spec(): a value carrying userinfo or query characters is
    dropped so proxy credentials never reach a child process environment.
    """
    if runtime:
        return {}
    return {
        key: environ[key]
        for key in PUBLIC_ENV_KEYS
        if key in environ and not any(ch in environ[key] for ch in "@?#")
    }


class Worker:
    """Own both anyio context managers in the same task, even during an upgrade."""
    def __init__(self, path, extra):
        self.path = path
        self.users = 0
        self.jobs = {}
        self.stop = asyncio.Event()
        self.ready = asyncio.get_running_loop().create_future()
        self.task = asyncio.create_task(self.serve(extra))

    async def serve(self, extra):
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client

        options = StdioServerParameters(
            command=sys.executable, args=["-I", str(self.path), *extra],
            env=service_env(os.environ, self.path.name == "runtime_server.py"))
        try:
            async with stdio_client(options) as streams, ClientSession(*streams) as client:
                async with asyncio.timeout(18):
                    await client.initialize()
                self.ready.set_result(client)
                await self.stop.wait()
        except Exception:
            if not self.ready.done():
                self.ready.set_exception(RuntimeError("SD MCP startup failed"))


class Pool:
    def __init__(self, select, extra=()):
        self.select = select
        self.extra = extra
        self.workers = {}
        self.current = None
        self.closing = set()

    def prune(self):
        now = time.monotonic()
        for path, worker in list(self.workers.items()):
            for job, expires in list(worker.jobs.items()):
                if now >= expires:
                    del worker.jobs[job]
            if worker.task.done() or (path != self.current and not worker.users and not worker.jobs):
                del self.workers[path]
                self.closing.add(worker.task)
                worker.task.add_done_callback(self.closing.discard)
                worker.stop.set()

    @asynccontextmanager
    async def borrow(self, job=None):
        self.prune()
        if job is None:
            path = self.select()
            self.current = path
            if path not in self.workers:
                self.workers[path] = Worker(path, self.extra)
            worker = self.workers[path]
        else:
            worker = next((w for w in self.workers.values() if job in w.jobs), None)
            if worker is None:
                raise ValueError("SD job missing or expired")
        worker.users += 1
        try:
            yield worker, await asyncio.shield(worker.ready)
        finally:
            worker.users -= 1
            self.prune()

    async def tools(self):
        async with self.borrow() as (_, client):
            return (await client.list_tools()).tools

    async def call(self, name, arguments):
        # Do not replay any request after a failed response or a lost connection.
        job = arguments["job"] if name == "task_step" else None
        async with self.borrow(job) as (worker, client):
            result = await client.call_tool(name, arguments)
            body = result.structuredContent or {}
            if name in ("evolve_run", "idea_tree_run") and not result.isError and body.get("job"):
                worker.jobs[body["job"]] = time.monotonic() + 900
            if job is not None:
                if body.get("status") in ("done", "failed"):
                    worker.jobs.pop(job, None)
                else:
                    worker.jobs[job] = time.monotonic() + 900
            return result

    async def reap(self):
        while True:
            await asyncio.sleep(30)
            self.prune()

    async def close(self):
        tasks = set(self.closing)
        for worker in self.workers.values():
            worker.stop.set()
            tasks.add(worker.task)
        await asyncio.gather(*tasks, return_exceptions=True)


async def main(root, name):
    from mcp.server.lowlevel import Server
    from mcp.server.stdio import stdio_server

    marker = Path(__file__).with_suffix(".active")
    pool = Pool(lambda: target(root, name, marker), tuple(sys.argv[1:]))
    server = Server(name)
    server.list_tools()(pool.tools)
    server.call_tool()(pool.call)
    reaper = asyncio.create_task(pool.reap())
    try:
        async with stdio_server() as (reader, writer):
            await server.run(reader, writer, server.create_initialization_options())
    finally:
        reaper.cancel()
        await asyncio.gather(reaper, return_exceptions=True)
        await pool.close()


if __name__ == "__main__":
    asyncio.run(main(Path(PACKAGE_ROOT), SERVICE))
