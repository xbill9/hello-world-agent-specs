"""The specs, the tags and the rendered builds (no model, no network)."""

import os
import unittest

from hellogen import specs


class Specs(unittest.TestCase):
    def setUp(self):
        self.spec, self.agents = specs.read()
        self.agent = self.agents[self.spec["agent"]]

    def refused(self, words):
        with self.assertRaisesRegex(specs.SpecError, words):
            specs.parse(self.spec, self.agents)

    def test_every_framework_has_every_destination(self):
        want = {f"{v}-{d}" for v in ("adk", "strands", "maf") for d in ("local", "gcp", "aws", "azure")}
        self.assertEqual(set(specs.parse(self.spec, self.agents).targets), want)

    def test_every_build_compiles_and_carries_the_spec(self):
        hello = specs.load()
        for t in hello.targets.values():
            with self.subTest(t.tag):
                files = specs.files(hello, t)
                for path, text in files.items():
                    if path.endswith(".py"):
                        compile(text, path, "exec")
                scope = {}
                main = files["app/main.py"].replace("from app", "#").replace("import os", "")
                stubs = {
                    "tools": specs.tool_module,
                    "recorded": lambda f: f.__name__,
                    "service": lambda *a: a,
                    "remote": lambda n, d: n,
                    "os": os,
                }
                stubs |= {"make_model": lambda *a, **k: (a, k), "HelloAgent": lambda **k: k}
                exec(main, stubs, scope)  # noqa: S102
                agent, name, _, tag, model = scope["app"]
                self.assertEqual(name, "weather_time_agent")
                self.assertEqual(scope["AGENTS"]["front_agent"]["tools"], ["time_agent", "weather_agent"])
                self.assertEqual((tag, model), (t.tag, t.dest["model"]))
                self.assertEqual(agent["instruction"], hello.agent["instruction"].strip())
                self.assertEqual(agent["tools"], hello.agent["tools"])

    def test_select(self):
        hello = specs.load()
        tags = lambda w: [t.tag for t in hello.select(w)]
        self.assertEqual(tags("adk-gcp"), ["adk-gcp"])
        self.assertEqual(tags("aws"), ["adk-aws", "strands-aws", "maf-aws"])
        self.assertEqual(len(tags("maf,azure")), 6)
        self.assertEqual(len(tags("all")), 12)
        with self.assertRaises(specs.SpecError):
            tags("adk-oracle")

    def test_unknown_things_are_refused(self):
        self.agent["temperature"] = 1
        self.refused("temperature")

    def test_unknown_tool(self):
        self.agent["tools"].append("get_stock_price")
        self.refused("get_stock_price")

    def test_unknown_destination_key(self):
        self.spec["destinations"]["gcp"]["zone"] = "a"
        self.refused("zone")

    def test_missing_destination_key(self):
        del self.spec["destinations"]["aws"]["region"]
        self.refused("region")

    def test_tag_without_a_destination(self):
        self.spec["targets"]["adk-oracle"] = 8599
        self.refused("adk-oracle")

    def test_remote_outside_the_mix(self):
        self.agents["specs/agents/front_agent.yaml"]["remotes"].append("news_agent")
        self.refused("news_agent")

    def test_mix_on_an_unknown_tag(self):
        self.spec["mix"]["time"]["tag"] = "adk-oracle"
        self.refused("adk-oracle")

    def test_shared_port(self):
        self.spec["targets"]["adk-gcp"] = self.spec["targets"]["adk-local"]
        self.refused("same port")


if __name__ == "__main__":
    unittest.main()
