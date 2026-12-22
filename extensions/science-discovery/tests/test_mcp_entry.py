"""Stable WorkSwarm registration and fail-closed upgrade boundaries."""

import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from package.plugins.research import mcp_entry, setup_sd as sd


class Entry(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.root = Path(d.name).resolve() / "science.discovery.native"
        self.state = self.root.parent / "state"
        self.source = (sd.PACKAGE / "mcp_entry.py").read_bytes()

    def release(self, num, name="sdresearch", provision=True):
        version = f"0.9.{num}"
        p = self.root / version / "plugins" / "research"
        file = p / mcp_entry.ENTRIES[name]
        file.parent.mkdir(exist_ok=True, parents=True)
        file.write_text(version)
        (p / "mcp_entry.py").write_bytes(self.source)
        (p / "manifest.json").write_text(json.dumps(dict(package=dict(
            id="science.discovery.research",version=version))))
        with patch.object(sd, "PACKAGE", p), patch.object(sd, "STATE_DIR", self.state):
            entry = sd.installed_entry(name, file)
            sd.bind_entry(name, file, entry, provision)
        return entry

    def test_fixed_command_and_validated_marker(self):
        for service in mcp_entry.ENTRIES:
            old = self.release(173, service)
            current = 174
            new = self.release(current, service)
            self.assertEqual(old, new)
            target = mcp_entry.target(self.root, service, new.with_suffix('.active'))
            self.assertEqual(target.read_text(), f"0.9.{current}")
            self.assertRaises(sd.CheckFailed, self.release, 173, service)
            self.assertRaises(sd.CheckFailed, self.release, 175, service, False)
            self.assertEqual(self.release(current, service, False), new)

    def test_changed_code_and_invalid_marker(self):
        entry = self.release(173)
        marker = entry.with_suffix(".active")
        script = mcp_entry.target(self.root,"sdresearch",marker)
        script.write_text("changed")
        self.assertRaises(ValueError,mcp_entry.target,self.root,"sdresearch",marker)
        marker.write_text("../outside " + "a"*64)
        self.assertRaises(ValueError,mcp_entry.target,self.root,"sdresearch",marker)

    def test_foreign_entry_is_not_replaced(self):
        entry = self.release(173)
        entry.write_text("local")
        self.assertRaises(sd.CheckFailed,self.release,174)
        self.assertEqual(entry.read_text(),"local")

    def test_previous_release_entry_is_replaced_on_upgrade(self):
        entry = self.release(173)
        previous = entry.read_bytes() + b"\n# previous release\n"
        entry.write_bytes(previous)
        new = self.release(174)
        self.assertEqual(new, entry)
        self.assertNotEqual(entry.read_bytes(), previous)
        self.assertTrue(entry.read_bytes().endswith(self.source))


class Routing(unittest.IsolatedAsyncioTestCase):
    async def test_existing_job_stays_with_its_worker(self):
        version = "old"
        calls = []
        async def serve(worker, extra):
            async def call(name, args):
                calls.append((worker.path,name))
                result = dict(job="job1") if name=="evolve_run" else dict(status="done")
                return SimpleNamespace(structuredContent=result, isError=False)
            worker.ready.set_result(SimpleNamespace(call_tool=call))
            await worker.stop.wait()

        pool = mcp_entry.Pool(lambda:version)
        with patch.object(mcp_entry.Worker, "serve", serve):
            try:
                await pool.call("evolve_run",{})
                version = "new"
                await pool.call("engine_status",{})
                self.assertEqual(set(pool.workers),{"old","new"})
                await pool.call("task_step",{"job":"job1"})
                self.assertEqual(set(pool.workers),{"new"})
                with self.assertRaises(ValueError):
                    await pool.call("task_step",{"job":"job1"})
                self.assertEqual(calls,[("old","evolve_run"),("new","engine_status"),("old","task_step")])
            finally:
                await pool.close()


class ServiceEnvironment(unittest.TestCase):
    def test_service_env_forwards_public_proxy_and_tls_only(self):
        source = {
            "SSL_CERT_FILE": "/etc/ssl/ca.pem",
            "HTTPS_PROXY": "http://proxy.internal:8080",
            "HTTP_PROXY": "http://proxy.internal:8080",
            "NO_PROXY": ".internal,localhost",
            "PATH": "/usr/bin",
            "CALC_HOME": "/tmp/home",
        }
        self.assertEqual(
            mcp_entry.service_env(source, False),
            {
                "SSL_CERT_FILE": "/etc/ssl/ca.pem",
                "HTTPS_PROXY": "http://proxy.internal:8080",
                "HTTP_PROXY": "http://proxy.internal:8080",
                "NO_PROXY": ".internal,localhost",
            },
        )

    def test_service_env_drops_credentialed_proxy_values(self):
        source = {
            "HTTPS_PROXY": "http://user:secret@proxy.internal:8080",
            "HTTP_PROXY": "http://user:secret@proxy.internal:8080",
            "NO_PROXY": "localhost",
        }
        self.assertEqual(mcp_entry.service_env(source, False), {"NO_PROXY": "localhost"})
        self.assertEqual(
            mcp_entry.service_env({"HTTPS_PROXY": "http://proxy?token=abc"}, False), {}
        )

    def test_service_env_runtime_server_never_forwards_proxy(self):
        source = {
            "SSL_CERT_FILE": "/etc/ssl/ca.pem",
            "HTTPS_PROXY": "http://proxy.internal:8080",
            "NO_PROXY": "localhost",
        }
        self.assertEqual(mcp_entry.service_env(source, True), {})

    def test_service_env_does_not_forward_api_keys(self):
        source = {
            "DEEPSEEK_API_KEY": "sk-" + "a" * 32,
            "SCIENCE_AGENT_LLM_WIKI_TOKEN": "secret-token",
            "SSL_CERT_FILE": "/etc/ssl/ca.pem",
        }
        self.assertEqual(mcp_entry.service_env(source, False), {"SSL_CERT_FILE": "/etc/ssl/ca.pem"})
