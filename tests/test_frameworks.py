"""Each framework's local build, served over HTTP, against a scripted OpenAI-compatible model."""

import copy
import dataclasses
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from hellogen import specs

EMPTY = {"content": ""}
CALL = {"tool_calls": [{"index": 0, "id": "c1", "type": "function",
                        "function": {"name": "get_current_time", "arguments": '{"city": "Tokyo"}'}}]}  # fmt: skip


class Model(BaseHTTPRequestHandler):
    """Plays one scripted message per request, as JSON or as a stream; keeps the requests."""

    script: list = []  # noqa: RUF012
    seen: list = []  # noqa: RUF012

    def log_message(self, *args):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.seen.append(body)
        if not self.script:
            self.send_error(400, "the script is over")
            return
        message = {"role": "assistant", **self.script.pop(0)}
        finish = "tool_calls" if "tool_calls" in message else "stop"
        base = {"id": "x", "created": 0, "model": body["model"]}
        usage = {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}
        if body.get("stream"):
            chunks = [{"choices": [{"index": 0, "delta": message, "finish_reason": None}]},
                      {"choices": [{"index": 0, "delta": {}, "finish_reason": finish}]}, {"choices": [], "usage": usage}]  # fmt: skip
            lines = [json.dumps({**base, "object": "chat.completion.chunk", **c}) for c in chunks]
            data, kind = "".join(f"data: {x}\n\n" for x in [*lines, "[DONE]"]), "text/event-stream"
        else:
            choice = {"index": 0, "message": message, "finish_reason": finish}
            data, kind = (
                json.dumps({**base, "object": "chat.completion", "choices": [choice], "usage": usage}),
                "application/json",
            )
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data.encode())))
        self.end_headers()
        self.wfile.write(data.encode())


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Frameworks:
    tag = ""

    @classmethod
    def setUpClass(cls):
        cls.model = ThreadingHTTPServer(("127.0.0.1", 0), Model)
        threading.Thread(target=cls.model.serve_forever, daemon=True).start()
        hello = specs.load()
        dest = copy.deepcopy(hello.targets[cls.tag].dest) | {"model_url": f"http://127.0.0.1:{cls.model.server_port}/v1"}
        cls.dir = tempfile.TemporaryDirectory()
        for path, text in specs.files(hello, dataclasses.replace(hello.targets[cls.tag], dest=dest)).items():
            (Path(cls.dir.name) / path).parent.mkdir(exist_ok=True)
            (Path(cls.dir.name) / path).write_text(text)
        port = free_port()
        cls.url = f"http://127.0.0.1:{port}"
        cls.log = open(Path(cls.dir.name) / "log", "w+")  # noqa: SIM115
        cls.app = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(port)], cwd=cls.dir.name,
                                   env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}, stdout=cls.log, stderr=cls.log)  # fmt: skip
        for _ in range(240):
            try:
                urllib.request.urlopen(cls.url + "/health", timeout=1).close()
                return
            except OSError:
                time.sleep(0.25)
        cls.tearDownClass()
        raise AssertionError("the build did not start")

    @classmethod
    def tearDownClass(cls):
        cls.app.terminate()
        cls.app.wait()
        cls.model.shutdown()
        cls.model.server_close()
        cls.log.close()
        cls.dir.cleanup()

    def run_turns(self, body, *script):
        Model.script[:], Model.seen[:] = script, []
        request = urllib.request.Request(self.url + "/run", json.dumps(body).encode(), {"Content-Type": "application/json"})
        with urllib.request.urlopen(request, timeout=60) as r:
            return json.load(r)

    def test_tool_call_then_reply(self):
        r = self.run_turns({"prompt": "What time is it in Tokyo?"}, CALL, {"content": "It is late."})
        self.assertEqual((r["tag"], r["replies"]), (self.tag, ["It is late."]))
        self.assertEqual([(c["name"], c["args"]) for c in r["calls"]], [("get_current_time", {"city": "Tokyo"})])
        self.assertIn("The current time in Tokyo is", r["calls"][0]["result"]["report"])
        self.assertIn("The current time in Tokyo is", json.dumps(Model.seen[1]["messages"]))
        tools = {t["function"]["name"]: t["function"] for t in Model.seen[0]["tools"]}
        self.assertEqual(set(tools), {"get_weather", "get_current_time", "get_time_difference"})
        self.assertEqual(set(tools["get_time_difference"]["parameters"]["properties"]), {"city_a", "city_b"})
        self.assertIn("does not have a live data provider", json.dumps(Model.seen[0]["messages"]))

    def test_empty_turn_is_asked_again(self):
        r = self.run_turns({"prompt": "Hi"}, EMPTY, EMPTY, {"content": "Hello."})
        self.assertEqual((r["replies"], len(Model.seen)), (["Hello."], 3))

    def test_second_turn_has_the_first_and_requests_are_separate(self):
        self.run_turns({"turns": ["one", "two"]}, {"content": "first"}, {"content": "second"})
        self.assertIn("first", json.dumps(Model.seen[1]["messages"]))
        self.run_turns({"prompt": "three"}, {"content": "third"})
        self.assertNotIn("first", json.dumps(Model.seen[0]["messages"]))

    def test_nothing_asked(self):
        with self.assertRaises(urllib.error.HTTPError) as e:
            self.run_turns({})
        self.assertEqual(e.exception.code, 422)
        e.exception.close()


class Adk(Frameworks, unittest.TestCase):
    tag = "adk-local"


class Strands(Frameworks, unittest.TestCase):
    tag = "strands-local"


class Maf(Frameworks, unittest.TestCase):
    tag = "maf-local"


if __name__ == "__main__":
    unittest.main()
