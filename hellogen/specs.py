"""Read specs/ and render one build per tag. A key the renderer does not know is an error."""

from __future__ import annotations

import inspect
import json
from dataclasses import dataclass
from pathlib import Path

import yaml

from hellogen.template import tools as tool_module

ROOT = Path(__file__).resolve().parent.parent
TEMPLATE = Path(__file__).resolve().parent / "template"
LOCKS = Path(__file__).resolve().parent / "locks"

# Which destination keys reach make_model(), under which name, for each kind of model API.
MODEL_ARGS = {
    "llamacpp": {"model_url": "url", "retry_empty": "retry_empty"},
    "vertex": {"model_location": "location"},
    "bedrock": {"region": "region"},
    "foundry": {},
}
# What each host needs in its destination block, on top of host, model and model_api.
HOSTS = {"docker": set(), "cloud-run": {"region"}, "agentcore": {"region"}, "container-apps": {"region", "foundry_group"}}

# Packages by framework and model API; `make lock` resolves them into locks/<tag>.txt.
SERVICE = ["fastapi", "uvicorn", "tzdata", "a2a-sdk[http-server]>=1.4.1", "httpx"]
REQUIREMENTS = {
    ("adk", "llamacpp"): ["google-adk>=2.17.1", "litellm>=1.114.1"],
    ("adk", "vertex"): ["google-adk>=2.17.1"],
    ("adk", "bedrock"): ["google-adk>=2.17.1", "litellm>=1.114.1", "boto3"],
    ("adk", "foundry"): ["google-adk>=2.17.1", "litellm>=1.114.1", "azure-identity"],
    ("strands", "llamacpp"): ["strands-agents[openai]>=1.71.0"],
    ("strands", "vertex"): ["strands-agents[gemini]>=1.71.0"],
    ("strands", "bedrock"): ["strands-agents>=1.71.0", "boto3"],
    ("strands", "foundry"): ["strands-agents[openai]>=1.71.0", "azure-identity"],
    ("maf", "llamacpp"): ["agent-framework-core>=1.29.0", "agent-framework-openai>=1.19.1"],
    ("maf", "vertex"): ["agent-framework-core>=1.29.0", "agent-framework-gemini>=1.0.0b261112"],
    ("maf", "bedrock"): ["agent-framework-core>=1.29.0", "agent-framework-bedrock>=1.0.0b261112", "boto3"],
    ("maf", "foundry"): ["agent-framework-core>=1.29.0", "agent-framework-openai>=1.19.1", "azure-identity"],
}


class SpecError(ValueError):
    """The spec asks for something this renderer cannot build."""


@dataclass(frozen=True)
class Target:
    tag: str
    variant: str
    destination: str
    port: int
    dest: dict  # the destination's block in hello.yaml

    @property
    def host(self) -> str:
        return self.dest["host"]

    @property
    def requirements(self) -> list[str]:
        return [*REQUIREMENTS[self.variant, self.dest["model_api"]], *SERVICE]


@dataclass(frozen=True)
class Part:
    """One agent of the mix: its spec, the tag it runs on unless told otherwise, and its port."""

    agent: dict
    tag: str
    port: int


@dataclass(frozen=True)
class Hello:
    name: str
    agent: dict
    mix: dict[str, Part]
    targets: dict[str, Target]

    def select(self, wanted: str) -> list[Target]:
        """The targets behind a tag, a variant, a destination, `all`, or several of these with commas."""
        out = {}
        for w in wanted.split(","):
            hits = [t for t in self.targets.values() if w in ("all", t.tag, t.variant, t.destination)]
            if not hits:
                raise SpecError(f"no target matches {w!r}; tags: {', '.join(self.targets)}")
            out.update({t.tag: t for t in hits})
        return list(out.values())


def _known(where: str, got: dict, required: set[str], optional: set[str] = frozenset()) -> None:
    if extra := set(got) - required - optional:
        raise SpecError(f"{where}: unsupported key(s) {sorted(extra)}")
    if missing := required - set(got):
        raise SpecError(f"{where}: missing key(s) {sorted(missing)}")


def check_agent(agent: dict) -> None:
    where = f"agent {agent.get('name')}"
    _known(where, agent, {"name", "description", "instruction"}, {"tools", "remotes", "evals"})
    offered = {n for n, f in inspect.getmembers(tool_module, inspect.isfunction) if n.startswith("get_")}
    if unknown := set(agent.get("tools", [])) - offered:
        raise SpecError(f"{where}: unknown tool(s) {sorted(unknown)}; known: {sorted(offered)}")


def parse(spec: dict, agents: dict[str, dict]) -> Hello:
    """The checked specs; `agents` holds each agent spec by the path hello.yaml gives."""
    _known("hello.yaml", spec, {"name", "agent", "variants", "destinations", "targets", "mix"})
    for agent in agents.values():
        check_agent(agent)
    if unknown := set(spec["variants"]) - {v for v, _ in REQUIREMENTS}:
        raise SpecError(f"unknown variant(s) {sorted(unknown)}")
    for name, d in spec["destinations"].items():
        where = f"destination {name}"
        if d.get("host") not in HOSTS:
            raise SpecError(f"{where}: unknown host {d.get('host')!r}; known: {sorted(HOSTS)}")
        if d.get("model_api") not in MODEL_ARGS:
            raise SpecError(f"{where}: unknown model_api {d.get('model_api')!r}; known: {sorted(MODEL_ARGS)}")
        args = set(MODEL_ARGS[d["model_api"]])
        _known(where, d, {"host", "model", "model_api"} | HOSTS[d["host"]] | (args - {"retry_empty"}), args)
    targets = {}
    for tag, port in spec["targets"].items():
        variant, _, destination = tag.partition("-")
        if variant not in spec["variants"] or destination not in spec["destinations"]:
            raise SpecError(f"target {tag!r} is not <variant>-<destination>")
        targets[tag] = Target(tag, variant, destination, port, spec["destinations"][destination])
    _known("mix", spec["mix"], {"front", "time", "weather"})
    mix = {}
    for role, m in spec["mix"].items():
        _known(f"mix {role}", m, {"agent", "tag", "port"})
        if m["tag"] not in targets:
            raise SpecError(f"mix {role}: unknown tag {m['tag']!r}")
        mix[role] = Part(agents[m["agent"]], m["tag"], m["port"])
    names = {p.agent["name"] for p in mix.values()}
    for agent in agents.values():
        if unknown := set(agent.get("remotes", [])) - (names - {agent["name"]}):
            raise SpecError(f"agent {agent['name']}: remote(s) not in the mix: {sorted(unknown)}")
    if len({x.port for x in [*targets.values(), *mix.values()]}) < len(targets) + len(mix):
        raise SpecError("two agents have the same port")
    return Hello(spec["name"], agents[spec["agent"]], mix, targets)


def read() -> tuple[dict, dict[str, dict]]:
    spec = yaml.safe_load((ROOT / "specs/hello.yaml").read_text())
    paths = [spec["agent"], *(m["agent"] for m in spec["mix"].values())]
    return spec, {path: yaml.safe_load((ROOT / path).read_text()) for path in paths}


def load() -> Hello:
    return parse(*read())


def _py(value) -> str:
    return json.dumps(value, ensure_ascii=False) if isinstance(value, str) else repr(value)


def _agent_entry(a: dict, about: dict[str, str]) -> str:
    items = [f"recorded(tools.{n})" for n in a.get("tools", [])]
    items += [f"remote({_py(n)}, {_py(about[n])})" for n in a.get("remotes", [])]
    lines = "".join(f"            {i},\n" for i in items)
    return f"""    {_py(a["name"])}: {{
        "description": {_py(a["description"])},
        "instruction": {_py(a["instruction"].strip())},
        "tools": [
{lines}        ],
    }},
"""


def agent_source(hello: Hello, t: Target) -> str:
    """app/main.py: the agents' text and tools from the specs, wired to this tag's framework and model."""
    names = MODEL_ARGS[t.dest["model_api"]]
    args = "".join(f", {arg}={_py(t.dest[key])}" for key, arg in names.items() if key in t.dest)
    agents = [hello.agent, *(p.agent for p in hello.mix.values())]
    about = {a["name"]: a["description"] for a in agents}
    entries = "".join(_agent_entry(a, about) for a in agents)
    return f"""# Generated by hellogen from specs/ for {t.tag}. Edit the spec, not this file.

import os

from app import tools
from app.framework import HelloAgent
from app.model import make_model
from app.remote import remote
from app.service import recorded, service

TAG = {_py(t.tag)}
MODEL = {_py(t.dest["model"])}

# AGENT picks the one this container is: the whole hello world, or one part of the mix.
AGENTS = {{
{entries}}}
NAME = os.environ.get("AGENT", {_py(hello.agent["name"])})

agent = HelloAgent(name=NAME, model=make_model(MODEL{args}), **AGENTS[NAME])

app = service(agent, NAME, AGENTS[NAME]["description"], TAG, MODEL)
"""


def files(hello: Hello, t: Target) -> dict[str, str]:
    """Every file of one build, by path."""
    api = t.dest["model_api"]
    lock = LOCKS / f"{t.tag}.txt"
    if not lock.exists():
        raise SpecError(f"{t.tag} has no locks/{t.tag}.txt: run `make lock`")
    copies = {
        "Dockerfile": TEMPLATE / "Dockerfile",
        "requirements.txt": lock,
        "app/tools.py": TEMPLATE / "tools.py",
        "app/service.py": TEMPLATE / "service.py",
        "app/remote.py": TEMPLATE / "remote.py",
        "app/framework.py": TEMPLATE / f"{t.variant}.py",
        "app/model.py": TEMPLATE / "models" / f"{t.variant}_{api}.py",
        **({"app/entra.py": TEMPLATE / "entra.py"} if api == "foundry" else {}),
    }
    return {"app/__init__.py": "", "app/main.py": agent_source(hello, t), **{k: p.read_text() for k, p in copies.items()}}
