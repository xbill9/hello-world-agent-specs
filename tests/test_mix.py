"""The mix over real A2A, offline: each framework as the front, time and weather agent, with a scripted model behind each."""

import dataclasses
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

from hellogen import evals, specs
from tests.test_frameworks import Model, free_port

ROTATIONS = [("adk", "strands", "maf"), ("strands", "maf", "adk"), ("maf", "adk", "strands")]


def call(name, **args):
    function = {"name": name, "arguments": json.dumps(args)}
    return {"tool_calls": [{"index": 0, "id": f"c-{name}", "type": "function", "function": function}]}


class Mix(unittest.TestCase):
    def fetch(self, url, body=None):
        data = None if body is None else json.dumps(body).encode()
        with urllib.request.urlopen(urllib.request.Request(url, data, {"Content-Type": "application/json"}), timeout=60) as r:
            return json.load(r)

    def start(self, hello, part, variant, port, script, urls):
        """One agent of the mix on a framework's local build, with a model server of its own."""
        handler = type("Scripted", (Model,), {"script": script, "seen": []})
        model = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=model.serve_forever, daemon=True).start()
        self.addCleanup(model.server_close)
        self.addCleanup(model.shutdown)
        t = hello.targets[f"{variant}-local"]
        t = dataclasses.replace(t, dest=t.dest | {"model_url": f"http://127.0.0.1:{model.server_port}/v1"})
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for path, text in specs.files(hello, t).items():
            (Path(tmp.name) / path).parent.mkdir(exist_ok=True)
            (Path(tmp.name) / path).write_text(text)
        env = {**os.environ, **urls, "AGENT": part.agent["name"], "PORT": str(port), "PYTHONDONTWRITEBYTECODE": "1"}
        app = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(port)], cwd=tmp.name, env=env,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)  # fmt: skip
        self.addCleanup(app.wait)
        self.addCleanup(app.terminate)
        return handler

    def test_every_framework_in_every_role(self):
        hello = specs.load()
        for order in ROTATIONS:
            with self.subTest(order):
                ports = {role: free_port() for role in hello.mix}
                urls = {f"{p.agent['name'].upper()}_URL": f"http://127.0.0.1:{ports[r]}/a2a" for r, p in hello.mix.items()}
                scripts = {
                    "front": [
                        call("time_agent", request="Time in Tokyo?"),
                        call("weather_agent", request="Weather in Tokyo?"),
                        {"content": "All done."},
                    ],
                    "time": [call("get_current_time", city="Tokyo"), {"content": "It is late in Tokyo."}],
                    "weather": [call("get_weather", city="Tokyo"), {"content": "No weather data."}],
                }
                fronts = {
                    role: self.start(hello, hello.mix[role], variant, ports[role], scripts[role], urls)
                    for role, variant in zip(hello.mix, order, strict=True)
                }
                for port in ports.values():
                    for _ in range(240):
                        try:
                            self.fetch(f"http://127.0.0.1:{port}/health")
                            break
                        except OSError:
                            time.sleep(0.25)
                r = self.fetch(f"http://127.0.0.1:{ports['front']}/run", {"prompt": "Time and weather in Tokyo?"})
                self.assertEqual((r["agent"], r["replies"]), ("front_agent", ["All done."]))
                self.assertEqual([c["remote"]["tag"] for c in r["calls"]], [f"{v}-local" for v in order[1:]])
                self.assertEqual([c["name"] for c in evals.tool_calls(r)], ["get_current_time", "get_weather"])
                heard = json.dumps(fronts["front"].seen[-1]["messages"])
                self.assertIn("It is late in Tokyo.", heard)
                self.assertIn("No weather data.", heard)


if __name__ == "__main__":
    unittest.main()
