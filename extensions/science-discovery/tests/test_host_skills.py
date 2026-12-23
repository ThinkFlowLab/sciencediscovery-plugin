"""Host resources take precedence over the bundled fallback."""
import tempfile
from pathlib import Path
import unittest
from unittest.mock import AsyncMock

from package.plugins.research import setup_sd, composer


class Skills(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.src = self.root / "incoming"
        self.results = dict(skipped=[], skills=[], failed=[])
        self.rpc = AsyncMock(return_value={"success": True})

    def add(self, name):
        folder = self.src / name
        folder.mkdir(parents=True)
        (folder / "SKILL.md").write_text("test")
        return folder

    async def test_precedence_and_no_force(self):
        for name in ("report-writer", "idea-tree-team", "evolve-design"):
            self.add(name)
        catalog = [
            dict(name="sd-report-writer", installed=True),
            dict(name="Report-Writer", installed=True, enabled=False),
            dict(name="sd-idea-tree-team", installed=True),
            dict(name="evolve-design", installed=False),
        ]
        await setup_sd.import_skills(self.rpc, self.src, catalog, self.results)
        self.rpc.assert_awaited_once_with(
            "skills.import_local", dict(path=str(self.src / "evolve-design"), force=False)
        )
        self.assertEqual(self.results["disabledSkills"], ["report-writer"])
        self.assertEqual(self.results["reused"], {
            "report-writer": "Report-Writer", "idea-tree-team": "sd-idea-tree-team"
        })

    async def test_builtin_over_legacy(self):
        self.add("skill-creator")
        entry = self.root / "workswarm-builtin" / "SKILL.md"
        folder = entry.parent / "references/capabilities/skill-creator"
        folder.mkdir(parents=True)
        entry.touch()
        (folder / "SKILL.md").touch()
        await setup_sd.import_skills(self.rpc, self.src, [
            dict(name="workswarm-builtin", source="builtin", path=str(entry)),
            dict(name="sd-skill-creator")
        ], self.results)
        self.rpc.assert_not_awaited()
        self.assertEqual(self.results["reused"], {"skill-creator": "workswarm-builtin"})

    def test_short_and_old_chips(self):
        for key in ("idea-tree-team", "literature-searcher", "evolve-design"):
            old = "sd-" + key
            self.assertEqual(composer.command(key+"主题", [key]),
                             composer.command(old+"主题", [old]))
            self.assertEqual(composer.command(key+"主题", []), (None, key+"主题"))

    def test_resource_names(self):
        docs = list((setup_sd.PACKAGE / "resources/skills").glob("*/SKILL.md"))
        self.assertEqual(len(docs), 17)
        for doc in docs:
            self.assertFalse(doc.parent.name.startswith("sd-"))
            self.assertIn("name: " + doc.parent.name + "\n", doc.read_text())
            self.assertNotIn("display_name: SD ·", doc.read_text())

    def test_pre_208_evolve_body_requires_sd_origin_and_exact_content(self):
        name = "evolve-design"
        old = (Path(__file__).with_name("fixtures") / "evolve-v207.md").read_text().strip()
        def source(v):
            return str(setup_sd.PACKAGE.parents[2] / f"0.9.{v}/plugins/research/resources/skills" / name)
        row = dict(name=name, installed=True, enabled=True, source="local", origin=source(80), content=old)
        self.assertTrue(setup_sd.native_skill(name, row))
        self.assertTrue(setup_sd.native_skill(name, dict(row, origin=source(207))))
        for changed in (dict(enabled=False), dict(content=old+" edit"), dict(source="builtin"),
                        dict(origin=source(209)), dict(origin=str(self.root)), dict(name="report-writer")):
            self.assertFalse(setup_sd.native_skill(name, dict(row, **changed)))

    def test_same_name_does_not_claim_user_content(self):
        name = "report-writer"
        entry = setup_sd.PACKAGE / "resources/skills" / name
        body = (entry / "SKILL.md").read_text().split("---", 2)[-1].strip()
        origin = setup_sd.PACKAGE.parents[2] / "0.9.60/plugins/research/resources/skills" / name
        row = dict(name=name, installed=True, enabled=True, source="local",
                   origin=str(origin), content=body)
        self.assertTrue(setup_sd.native_skill(name, row))
        for overrides in (dict(content="My own report"), dict(origin=str(self.root)),
                          dict(enabled=False), dict(installed=False), dict(origin=None)):
            self.assertFalse(setup_sd.native_skill(name, dict(row, **overrides)))

    async def test_second_import_is_idempotent(self):
        from contextlib import asynccontextmanager
        from unittest.mock import AsyncMock, patch

        skills = sorted(
            p.name for p in (setup_sd.PACKAGE / "resources/skills").iterdir()
            if (p / "SKILL.md").is_file()
        )
        experts = sorted(
            p.name for p in (setup_sd.PACKAGE / "resources/experts").glob("sd-*")
        )
        self.assertEqual(len(skills), 17)
        self.assertEqual(len(experts), 9)
        catalog = [
            dict(name=n, installed=True, enabled=(n != "report-writer"), source="local")
            for n in skills
        ]
        templates = [dict(id=n, installed=True) for n in experts]
        calls = []

        @asynccontextmanager
        async def gateway():
            async def rpc(method, args):
                calls.append((method, args))
                if method == "skills.list":
                    return dict(skills=catalog)
                if method == "agent_templates.list":
                    return dict(templates=templates)
                raise AssertionError(method)
            yield rpc

        with patch.object(setup_sd, "local_gateway", gateway), \
                patch.object(setup_sd, "connect_service", AsyncMock(return_value="connected")), \
                patch.object(setup_sd, "host_sources", AsyncMock(return_value=None)), \
                patch.object(setup_sd, "health", AsyncMock(return_value="ok")):
            results = await setup_sd.import_resources()
        self.assertEqual([m for m, _ in calls], ["skills.list", "agent_templates.list"])
        self.assertEqual(results["skills"], [])
        self.assertEqual(results["experts"], [])
        self.assertEqual(results["failed"], [])
        self.assertEqual(results["disabledSkills"], ["report-writer"])
        self.assertEqual(results["reused"], {n: n for n in skills})
        self.assertEqual(results["reusedExperts"], {n: n for n in experts})
        self.assertEqual(len(results["skipped"]), len(skills) + len(experts))
