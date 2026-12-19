import json, unittest
from types import SimpleNamespace
from dataclasses import dataclass
from package.plugins.research import ideas, prompt_sd


@dataclass(frozen=True)
class Result:
    sections: tuple


def part(id, text):
    return prompt_sd.PromptSectionSpec(
        id=id,
        text=text,
        priority=10,
        carrier="system_message",
        category=None,
        detail={},
    )


class PromptTest(unittest.TestCase):
    def test_declaration_and_delegation_match_visible_tools(self):
        tools = ["task_tool", "subagent_spawn", "subagent_wait", "declare_artifact"]
        def render(names, brief=False):
            return prompt_sd.compose(Result(()), names, "off", "", brief=brief).sections[0].text
        full = render(tools)
        self.assertIn("declare_artifact", full)
        self.assertIn("subagent_spawn", full)
        self.assertIn("不可交给浏览器", full)
        self.assertNotIn("subagent_spawn", render(["task_tool"]))
        for body in (render([]), render(tools, True)):
            self.assertNotIn("declare_artifact", body)
            self.assertNotIn("subagent_spawn", body)

    def test_identity(self):
        for prefix in prompt_sd.KNOWN:
            before = Result(
                (
                    part("identity", prefix + "\n\nIMPORTANT: privacy"),
                    part("safety", "safety policies"),
                    part("skills", "host skills"),
                    part("memory_forbidden", "memory policy"),
                )
            )
            new = prompt_sd.compose(before, ["fetch_webpage", "web_search"], "off", "")
            self.assertTrue(
                new.sections[0].text.startswith(
                    "You are a local science analysis agent. Inspect data before analyzing it."
                )
            )
            self.assertIn("fetch_webpage before claiming", new.sections[0].text)
            self.assertEqual(new.sections[1].text, "IMPORTANT: privacy")
            self.assertEqual(new.sections[2:], before.sections[1:])
            self.assertTrue(before.sections[0].text.startswith(prefix))
            self.assertEqual(
                prompt_sd.compose(new, [], "tree", "question").sections[1:],
                new.sections[1:],
            )

    def test_brief_preserves_workspace_and_host_sections(self):
        src = Result((part("safety", "safety policies"), part("skills", "host skills")))
        short = prompt_sd.compose(src, [], "off", "", brief=True)
        self.assertEqual(src.sections, short.sections[1:])
        body = short.sections[0].text
        self.assertIn("ScienceDiscovery", body)
        self.assertIn(prompt_sd.BASE, body)
        self.assertNotIn("create_evolve_run", body)
        for mode in ("off", "tree"):
            regular = prompt_sd.compose(short, [], mode, "")
            self.assertIn("create_evolve_run", regular.sections[0].text)
            self.assertEqual(regular.sections[1:], src.sections)

    def test_expert(self):
        expert = part("identity", "A custom specialist")
        self.assertIn(
            expert, prompt_sd.compose(Result((expert,)), [], "analysis", "").sections
        )

    def test_tree_engine(self):
        for level in (1, 2, 3):
            s = dict(
                mode="tree",
                budget=57,
                depth=7,
                width=level,
                active=0,
                branches=[{"name": "not system text", "notes": ["not system text"]}],
            )
            lead = prompt_sd.tree_instructions(s)
            rendered = json.JSONDecoder().raw_decode(lead[lead.index("{") :])[0]
            job = ideas.start(ideas.plan(s), "fixture")
            for k, v in rendered.items():
                self.assertEqual(v, job["settings"][k])
            self.assertEqual(rendered["maxNodes"], 57)
            self.assertNotIn("not system text", lead)
            s["branches"][0]["research"] = job
            s["width"] = 0
            job["settings"]["designSystemPrompt"] = "bad untrusted material"
            job["settings"]["maxNodes"] = "bad untrusted material"
            lead = prompt_sd.tree_instructions(s)
            self.assertNotIn("bad untrusted material", lead)
            self.assertIn(job["settings"]["explorationIntensity"], lead)

    def test_sd_only(self):
        for mode in (
            "literature",
            "design",
            "analysis",
            "review",
            "report",
            "tree",
            "evolve",
        ):
            sd = prompt_sd.compose(Result(()), [], mode, "target").sections[0].text
            self.assertIn("科研模式工具边界", sd)
            self.assertIn("[题名](来源网址)", sd)
            self.assertIn("target", sd)
            self.assertNotIn("web_fetch", sd)
            self.assertNotIn("run_shell", sd)
