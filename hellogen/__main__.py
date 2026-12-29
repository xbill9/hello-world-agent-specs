"""hellogen: one agent spec, built for every <framework>-<destination> tag in specs/hello.yaml.

python3 -m hellogen list                 the tags, with their model and host
python3 -m hellogen plan | generate      what would change in build/ | write it
python3 -m hellogen check                exit 1 if build/ is stale
python3 -m hellogen lock                 resolve every build's requirements again (needs uv)
python3 -m hellogen up | down            run the containers here, with each tag's own model | stop them
python3 -m hellogen ask "..." | eval     one conversation | the spec's cases (--at here|cloud)
python3 -m hellogen mix                  run the front, time and weather agents here, each on any tag, over A2A
python3 -m hellogen apply | destroy      deploy to each tag's destination | delete that

-t takes a tag (adk-gcp), a framework (adk), a destination (gcp), `all`, or several with commas;
down, ask and eval also take `mix`: the three agents that `hellogen mix` started.
"""

from __future__ import annotations

import argparse
import dataclasses
import difflib
import importlib
import json
import os
import subprocess
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from statistics import median

import yaml

from hellogen import evals, specs
from hellogen.specs import LOCKS, ROOT, Target

BUILD = ROOT / "build"
WORK = ROOT / ".hellogen"
CLOUDS = {"cloud-run": ("gcp", "CloudRun"), "agentcore": ("aws", "AgentCore"), "container-apps": ("azure", "ContainerApps")}


def cloud(hello: specs.Hello, host: str):
    """The deployer for one kind of host; its SDK or CLI is only needed when it is used."""
    module, cls = CLOUDS[host]
    return getattr(importlib.import_module(f"hellogen.{module}"), cls)(hello)


# --------------------------------------------------------------------------- build/


def drift(hello: specs.Hello) -> dict[str, tuple[str | None, str | None]]:
    """Files whose content in build/ (first) differs from what the specs give (second)."""
    want = {f"{t.tag}/{path}": text for t in hello.targets.values() for path, text in specs.files(hello, t).items()}
    found = [p for p in BUILD.rglob("*") if p.is_file() and "__pycache__" not in p.parts] if BUILD.exists() else []
    have = {p.relative_to(BUILD).as_posix(): p.read_text() for p in found}
    return {f: (have.get(f), want.get(f)) for f in sorted(want.keys() | have.keys()) if have.get(f) != want.get(f)}


def cmd_list(hello, targets, args) -> int:
    for t in targets:
        print(f"{t.tag:14} :{t.port}  {t.dest['model']:30} {t.dest['model_api']:9} {t.host}")
    return 0


def cmd_plan(hello, targets, args) -> int:
    changes = drift(hello)
    for f, (old, new) in changes.items():
        print(f"  {'+' if old is None else '-' if new is None else '~'}{f}")
        if args.diff and None not in (old, new):
            sys.stdout.writelines(difflib.unified_diff(old.splitlines(True), new.splitlines(True), f"build/{f}", f"specs/{f}"))
    print(f"{len(changes)} file(s) in build/ would change")
    return 0


def cmd_generate(hello, targets, args) -> int:
    changes = drift(hello)
    for f, (_, new) in changes.items():
        path = BUILD / f
        if new is None:
            path.unlink()
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(new)
    print(f"build/: {len(hello.targets)} builds, {len(changes)} file(s) changed")
    return 0


def cmd_check(hello, targets, args) -> int:
    if changes := drift(hello):
        print("build/ is stale, run `make generate`: " + ", ".join(changes))
        return 1
    print("build/ matches specs/")
    return 0


def cmd_lock(hello, targets, args) -> int:
    LOCKS.mkdir(exist_ok=True)

    def one(t: Target) -> str:
        cmd = ["uv", "pip", "compile", "-q", "--upgrade", "--python-version", "3.14", "--prerelease", "if-necessary-or-explicit",
               "--python-platform", "linux", "--no-header", "--no-annotate", "-", "-o", str(LOCKS / f"{t.tag}.txt")]  # fmt: skip
        res = subprocess.run(cmd, input="\n".join(t.requirements), text=True, capture_output=True, check=False)
        return f"{t.tag}: {res.stderr.strip()[-1500:] or 'locked'}" if res.returncode else f"{t.tag}: locked"

    with ThreadPoolExecutor(4) as pool:
        lines = list(pool.map(one, targets))
    print("\n".join(lines))
    return int(any(not line.endswith(": locked") for line in lines))


# --------------------------------------------------------------------------- this machine


def container(t: Target) -> str:
    return f"hello-{t.tag}"


def here_url(t: Target) -> str:
    return f"http://127.0.0.1:{t.port}"


def credentials(t: Target) -> tuple[list[str], dict[str, str]]:
    """Docker arguments and environment that let a container here call its model with this machine's sign-in."""
    api = t.dest["model_api"]
    if api == "vertex":
        from hellogen.gcp import project

        adc = Path.home() / ".config/gcloud/application_default_credentials.json"
        mount = ["-v", f"{adc}:/tmp/adc.json:ro", "-e", "GOOGLE_APPLICATION_CREDENTIALS=/tmp/adc.json"]
        return [*mount, "-e", "GOOGLE_CLOUD_PROJECT"], {"GOOGLE_CLOUD_PROJECT": project()}
    if api == "bedrock":
        # `aws login` credentials refresh themselves through files in ~/.aws, so it is writable.
        return ["-v", f"{Path.home() / '.aws'}:/tmp/home/.aws", "-e", "AWS_PROFILE"], {}
    if api == "foundry":
        from hellogen import azure

        env = {"FOUNDRY_ENDPOINT": azure.endpoint(t.dest["foundry_group"]), "FOUNDRY_TOKEN": azure.token()}
        return ["-e", "FOUNDRY_ENDPOINT", "-e", "FOUNDRY_TOKEN"], env
    return [], {}


def fetch(url: str, body: dict | None = None, timeout: float = 600) -> dict:
    data = None if body is None else json.dumps(body).encode()
    with urllib.request.urlopen(urllib.request.Request(url, data, {"Content-Type": "application/json"}), timeout=timeout) as r:
        return json.load(r)


def start(t: Target, name: str = "", settings: dict[str, str] | None = None) -> bool:
    """Build one tag's image and start it on 127.0.0.1 and the target's port, as `name`, with these settings."""
    image, name = container(t), name or container(t)
    subprocess.run(["docker", "build", "-q", "-t", image, str(BUILD / t.tag)], check=True, stdout=subprocess.DEVNULL)
    subprocess.run(["docker", "rm", "-f", name], check=False, capture_output=True)
    extra, env = credentials(t)
    extra += [x for k, v in (settings or {}).items() for x in ("-e", f"{k}={v}")]
    subprocess.run(["docker", "run", "-d", "--init", "--name", name, "--network", "host", "--user", str(os.getuid()),
                    "-e", "HOME=/tmp/home", "-e", "HOST=127.0.0.1", "-e", f"PORT={t.port}", *extra, image],
                   check=True, stdout=subprocess.DEVNULL, env={**os.environ, **env})  # fmt: skip
    for _ in range(60):
        try:
            fetch(here_url(t) + "/health", timeout=2)
            print(f"{t.tag:14} {here_url(t)}", flush=True)
            return True
        except OSError:
            time.sleep(1)
    print(f"{t.tag:14} did not start; see `docker logs {name}`", flush=True)
    return False


def cmd_up(hello, targets, args) -> int:
    """Start one container per tag, four at a time."""
    cmd_generate(hello, targets, args)
    with ThreadPoolExecutor(4) as pool:
        return int(not all(list(pool.map(start, targets))))


def cmd_mix(hello, targets, args) -> int:
    """Start the three agents of the mix, each on the tag given for it, and tell the front one where the others are."""
    cmd_generate(hello, targets, args)
    chosen = {role: getattr(args, role) or part.tag for role, part in hello.mix.items()}
    if unknown := set(chosen.values()) - set(hello.targets):
        raise specs.SpecError(f"unknown tag(s) {sorted(unknown)}; tags: {', '.join(hello.targets)}")
    urls = {f"{p.agent['name'].upper()}_URL": f"http://127.0.0.1:{p.port}/a2a" for p in hello.mix.values()}

    def one(role: str) -> bool:
        part = hello.mix[role]
        t = dataclasses.replace(hello.targets[chosen[role]], port=part.port)
        return start(t, f"hello-mix-{role}", {"AGENT": part.agent["name"], **urls})

    with ThreadPoolExecutor(3) as pool:
        ok = all(list(pool.map(one, hello.mix)))
    for role, tag in chosen.items():
        print(f"{role:8} {tag:14} {hello.targets[tag].dest['model']}")
    return int(not ok)


def running_mix(hello: specs.Hello) -> Target:
    """The mix that is up, as one target: the front agent's address, named after all three tags."""
    try:
        parts = {role: fetch(f"http://127.0.0.1:{p.port}/health", timeout=5) for role, p in hello.mix.items()}
    except OSError as e:
        raise specs.SpecError(f"the mix is not running, start it with `make mix`: {e}") from e
    models = " + ".join(dict.fromkeys(p["model"] for p in parts.values()))
    dest = {"host": "docker", "model": models}
    return Target("+".join(p["tag"] for p in parts.values()), "mix", "local", hello.mix["front"].port, dest)


def cmd_down(hello, targets, args) -> int:
    if args.target == "mix":
        names = [f"hello-mix-{role}" for role in hello.mix]
        subprocess.run(["docker", "rm", "-f", *names], check=False, capture_output=True)
        print("stopped the mix")
        return 0
    for t in targets:
        if subprocess.run(["docker", "rm", "-f", container(t)], check=False, capture_output=True, text=True).stdout:
            print(f"stopped {t.tag}")
    return 0


# --------------------------------------------------------------------------- the destinations


def by_host(targets: list[Target]) -> dict[str, list[Target]]:
    out: dict[str, list[Target]] = {}
    for t in targets:
        out.setdefault(t.host, []).append(t)
    return out


def cmd_apply(hello, targets, args) -> int:
    """Deploy each tag to its destination; for local ones that is `up`."""
    cmd_generate(hello, targets, args)
    failed = 0
    for host, mine in by_host(targets).items():
        if host == "docker":
            failed |= cmd_up(hello, mine, args)
        else:
            cloud(hello, host).apply(mine, BUILD, WORK / "deploy")
    return failed


def cmd_destroy(hello, targets, args) -> int:
    for host, mine in by_host(targets).items():
        if host == "docker":
            cmd_down(hello, mine, args)
        else:
            cloud(hello, host).destroy(mine, everything=len(mine) == sum(t.host == host for t in hello.targets.values()))
    return 0


def caller(hello: specs.Hello, at: str):
    """A function that sends a conversation to a tag, here or where it is deployed."""
    clouds = {}

    def call(t: Target, turns: list[str]) -> dict:
        if at == "here" or t.host == "docker":
            return fetch(here_url(t) + "/run", {"turns": turns})
        if t.host not in clouds:
            clouds[t.host] = cloud(hello, t.host)
        return clouds[t.host].run(t, {"turns": turns})

    return call


def trace(r: dict, depth: int = 0) -> list[str]:
    """Who answered with which tools, one line per agent, those asked over A2A below the one that asked."""
    used = ", ".join(f"{c['name']}({', '.join(map(str, c['args'].values()))})" for c in r["calls"]) or "no tools"
    lines = [f"{'  ' * depth}[{r['agent']} on {r['tag']}, {r['model']}, {r['seconds']} s, {used}]"]
    return lines + [x for c in r["calls"] if "remote" in c for x in trace(c["remote"], depth + 1)]


def cmd_ask(hello, targets, args) -> int:
    call, failed = caller(hello, args.at), 0
    for t in targets:
        try:
            r = call(t, args.turns)
        except OSError as e:
            print(f"[{t.tag}] FAILED {type(e).__name__}: {e}")
            failed = 1
            continue
        print("\n".join(trace(r)))
        print("\n".join(r["replies"]) + "\n", flush=True)
    return failed


def cmd_eval(hello, targets, args) -> int:
    """Every case --trials times, one at a time for each tag; counts are computed here from the raw rows."""
    cases = yaml.safe_load((ROOT / hello.agent["evals"]["dataset"]).read_text())
    call = caller(hello, args.at)
    out = ROOT / "results" / f"{datetime.now(UTC):%Y%m%dT%H%M%SZ}-{args.target.replace(',', '+')}-{args.at}"
    out.mkdir(parents=True)

    def one(t: Target) -> dict:
        rows = []
        for trial in range(args.trials):
            for case in cases:
                row, t0 = {"id": case["id"], "trial": trial}, time.time()
                try:
                    reply = call(t, case["turns"])
                    row |= {"reply": reply, "checks": evals.grade(case, reply)}
                    row["passed"] = all(row["checks"].values())
                except (OSError, ValueError, KeyError) as e:
                    row |= {"error": f"{type(e).__name__}: {e}", "passed": False}
                row["client_seconds"] = round(time.time() - t0, 3)
                rows.append(row)
        (out / f"{t.tag}.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))
        failures = [f"{r['id']}: " + (r.get("error") or ", ".join(k for k, v in r["checks"].items() if not v))
                    for r in rows if not r["passed"]]  # fmt: skip
        return {"model": t.dest["model"], "passed": sum(r["passed"] for r in rows), "of": len(rows),
                "errors": sum("error" in r for r in rows),
                "median_seconds": round(median(r["client_seconds"] for r in rows), 2), "failures": failures}  # fmt: skip

    # Tags on the local model share one server, which takes one request at a time.
    groups = [[t for t in targets if t.host == "docker"], *([t] for t in targets if t.host != "docker")]
    with ThreadPoolExecutor(12) as pool:
        done = list(pool.map(lambda group: [(t.tag, one(t)) for t in group], groups))
    summary = {"at": args.at, "trials": args.trials, "targets": {tag: r for group in done for tag, r in group}}
    (out / "summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n")
    for tag, r in summary["targets"].items():
        print(f"{tag:14} {r['passed']} of {r['of']}  median {r['median_seconds']} s  {r['model']}")
        for f in r["failures"]:
            print(f"    {f}")
    print(f"results in {out.relative_to(ROOT)}")
    return int(any(r["passed"] < r["of"] for r in summary["targets"].values()))


def main() -> int:
    ap = argparse.ArgumentParser(prog="hellogen", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("list", "plan", "generate", "check", "lock", "up", "mix", "down", "ask", "eval", "apply", "destroy"):
        p = sub.add_parser(name)
        p.add_argument("-t", "--target", default="all" if name in ("list", "lock") else "local")
        if name == "mix":
            for role in ("front", "time", "weather"):
                p.add_argument(f"--{role}", metavar="TAG", help="default: the one in specs/hello.yaml")
        if name == "plan":
            p.add_argument("--diff", action="store_true")
        if name in ("ask", "eval"):
            p.add_argument("--at", choices=["here", "cloud"], default="here")
        if name == "ask":
            p.add_argument("turns", nargs="+", help="the user turns of one conversation")
        if name == "eval":
            p.add_argument("--trials", type=int, default=1)
    args = ap.parse_args()
    try:
        hello = specs.load()
        if args.target == "mix" and args.cmd in ("down", "ask", "eval"):
            targets = [] if args.cmd == "down" else [running_mix(hello)]
        else:
            targets = hello.select(args.target)
        return globals()[f"cmd_{args.cmd}"](hello, targets, args)
    except specs.SpecError as e:
        print(e, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
