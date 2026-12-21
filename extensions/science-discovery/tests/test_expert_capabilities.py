"""Expert templates bind their bundled role skill (upstream built-ins)."""
import json, re, unittest
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
PACKAGE = BASE / "package" / "plugins" / "research"
EXPERTS = PACKAGE / "resources" / "experts"
SKILLS = PACKAGE / "resources" / "skills"
ROLE_SKILLS = {
    "sd-assessment-screener": "assessment-screening",
    "sd-code-engineer": "code-engineer",
    "sd-creative-material-design": "creative-material-design",
    "sd-evidence-extractor": "evidence-extractor",
    "sd-insight-aggregator": "insight-aggregator",
    "sd-literature-searcher": "literature-searcher",
    "sd-report-writer": "report-writer",
    "sd-result-evaluator": "result-evaluator",
}


def manifest(name):
    return json.loads((EXPERTS / name / "manifest.json").read_text(encoding="utf-8"))


class ExpertCapabilities(unittest.TestCase):
    def test_bundled_role_skill_matches_source_skill_for_all_eight_role_experts(self):
        for expert, skill in ROLE_SKILLS.items():
            entries = manifest(expert)["skills"]
            self.assertEqual(entries, [{"dir": f"./skills/{skill}", "mode": "all"}], expert)
            bundled = EXPERTS / expert / "skills" / skill / "SKILL.md"
            source = SKILLS / skill / "SKILL.md"
            self.assertTrue(bundled.is_file(), bundled)
            self.assertEqual(bundled.read_bytes(), source.read_bytes(), expert)

    def test_main_science_discovery_expert_keeps_no_bundled_skill(self):
        self.assertEqual(manifest("sd-sciencediscovery")["skills"], [])
        self.assertFalse((EXPERTS / "sd-sciencediscovery" / "skills").exists())

    def test_bundled_skill_directory_stays_inside_expert_package_and_names_skill(self):
        for expert, skill in ROLE_SKILLS.items():
            package_root = (EXPERTS / expert).resolve()
            for entry in manifest(expert)["skills"]:
                self.assertRegex(entry["dir"], r"^\./skills/[a-z][a-z0-9-]*$")
                directory = (EXPERTS / expert / entry["dir"]).resolve()
                self.assertTrue(directory.is_relative_to(package_root), expert)
                self.assertFalse(directory.is_symlink(), expert)
                doc = directory / "SKILL.md"
                self.assertTrue(doc.is_file(), doc)
                self.assertFalse(doc.is_symlink(), doc)
                text = doc.read_text(encoding="utf-8")
                match = re.match(r"^---\s*\n(.*?)\n---", text, re.S)
                self.assertIsNotNone(match, expert)
                self.assertRegex(match.group(1), rf"(?m)^name:\s*{re.escape(skill)}\s*$")

    def test_archive_carries_seventeen_top_level_and_eight_bundled_skills(self):
        import zipfile
        with zipfile.ZipFile(BASE / "ScienceDiscovery-0.9.244.zip") as z:
            names = z.namelist()
        top = [n for n in names if n.startswith("plugins/research/resources/skills/") and n.endswith("/SKILL.md")]
        bundled = [n for n in names if "/experts/" in n and "/skills/" in n and n.endswith("/SKILL.md")]
        self.assertEqual(len(top), 17)
        self.assertEqual(len(bundled), 8)
        for expert, skill in ROLE_SKILLS.items():
            self.assertIn(f"plugins/research/resources/experts/{expert}/skills/{skill}/SKILL.md", names)


if __name__ == "__main__":
    unittest.main()
