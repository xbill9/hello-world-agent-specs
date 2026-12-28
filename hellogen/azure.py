"""The azure destination: one Azure Container App per tag, calling a Microsoft Foundry deployment.

Ingress is limited to the IP address that ran `apply`; the apps have no other authentication.
"""

from __future__ import annotations

import ipaddress
import json
import os
import subprocess
import time
import urllib.request
from pathlib import Path

from hellogen.specs import Hello, Target

GROUP, ENV, IDENTITY = "hello-agents-rg", "hello-agents-env", "hello-agents"
API = "2025-07-01"


def az(*args: str, check: bool = True):
    res = subprocess.run(["az", *args, "-o", "json", "--only-show-errors"], text=True, capture_output=True, check=False)
    if res.returncode:
        if check:
            raise SystemExit(f"az {' '.join(args[:4])} failed:\n{res.stderr[-3000:]}")
        return None
    return json.loads(res.stdout) if res.stdout.strip() else {}


def foundry(group: str) -> dict:
    """The Foundry account in this resource group."""
    found = [a for a in az("cognitiveservices", "account", "list", "-g", group) if a["kind"] == "AIServices"]
    if len(found) != 1:
        raise SystemExit(f"expected one Foundry account in {group}, found {len(found)}")
    return found[0]


def endpoint(group: str) -> str:
    return os.environ.get("FOUNDRY_ENDPOINT") or f"https://{foundry(group)['name']}.openai.azure.com"


def token() -> str:
    """An Entra token for Foundry from `az login`, for containers on this machine, which have no az."""
    return az("account", "get-access-token", "--scope", "https://ai.azure.com/.default")["accessToken"]


class ContainerApps:
    def __init__(self, hello: Hello):
        dest = next(t.dest for t in hello.targets.values() if t.host == "container-apps")
        self.where, self.foundry_group = dest["region"], dest["foundry_group"]
        self.sub = az("account", "show")["id"]
        self.registry = f"helloagents{self.sub.replace('-', '')[:8]}"
        self.scope = f"/subscriptions/{self.sub}/resourceGroups/{GROUP}"

    def base(self) -> dict:
        """Group, registry, environment and an identity that may pull the images and call the model."""
        on = ["-g", GROUP, "-l", self.where]
        az("group", "create", "-n", GROUP, "-l", self.where)
        registry = az("acr", "create", *on, "-n", self.registry, "--sku", "Basic", "--admin-enabled", "false")
        az("containerapp", "env", "create", *on, "-n", ENV, "--logs-destination", "none")
        identity = az("identity", "create", *on, "-n", IDENTITY)
        for role, scope in (("AcrPull", registry["id"]), ("Foundry User", foundry(self.foundry_group)["id"])):
            az("role", "assignment", "create", "--assignee-object-id", identity["principalId"],
               "--assignee-principal-type", "ServicePrincipal", "--role", role, "--scope", scope)  # fmt: skip
        return identity

    def push(self, targets: list[Target], build: Path) -> dict[str, str]:
        """Build and push each image; each app gets its image by digest."""
        server, refs = f"{self.registry}.azurecr.io", {}
        subprocess.run(["az", "acr", "login", "-n", self.registry, "--only-show-errors"], check=True)
        try:
            for t in targets:
                ref = f"{server}/{t.tag}"
                subprocess.run(["docker", "build", "-q", "-t", ref, str(build / t.tag)], check=True, stdout=subprocess.DEVNULL)
                subprocess.run(["docker", "push", "-q", ref], check=True, stdout=subprocess.DEVNULL)
                subprocess.run(["docker", "rmi", ref], check=True, stdout=subprocess.DEVNULL)
                digest = az("acr", "repository", "show", "-n", self.registry, "--image", f"{t.tag}:latest")["digest"]
                refs[t.tag] = f"{ref}@{digest}"
        finally:
            subprocess.run(["docker", "logout", server], check=False, stdout=subprocess.DEVNULL)
        return refs

    def body(self, t: Target, image: str, identity: dict, caller: str) -> dict:
        """The whole app in one request, so it never has ingress without its IP rule."""
        env = {
            "FOUNDRY_ENDPOINT": endpoint(self.foundry_group),
            "AZURE_CLIENT_ID": identity["clientId"],
            "AGENT_HOST": "container-apps",
        }
        rule = {"name": "caller", "action": "Allow", "ipAddressRange": f"{caller}/32"}
        return {
            "location": self.where,
            "identity": {"type": "UserAssigned", "userAssignedIdentities": {identity["id"]: {}}},
            "properties": {
                "environmentId": f"{self.scope}/providers/Microsoft.App/managedEnvironments/{ENV}",
                "configuration": {
                    "activeRevisionsMode": "Single",
                    "ingress": {
                        "external": True,
                        "targetPort": 8080,
                        "transport": "auto",
                        "allowInsecure": False,
                        "ipSecurityRestrictions": [rule],
                    },
                    "registries": [{"server": f"{self.registry}.azurecr.io", "identity": identity["id"]}],
                },
                "template": {
                    "containers": [
                        {
                            "name": t.tag,
                            "image": image,
                            "resources": {"cpu": 0.5, "memory": "1Gi"},
                            "env": [{"name": k, "value": v} for k, v in env.items()],
                        }
                    ],
                    "scale": {"minReplicas": 0, "maxReplicas": 1},
                },
            },
        }

    def arm(self, method: str, t: Target, body: dict | None = None, check: bool = True):
        url = f"https://management.azure.com{self.scope}/providers/Microsoft.App/containerApps/hello-{t.tag}?api-version={API}"
        return az("rest", "--method", method, "--url", url, *(["--body", json.dumps(body)] if body else []), check=check)

    def apply(self, targets: list[Target], build: Path, work: Path) -> None:
        with urllib.request.urlopen("https://checkip.amazonaws.com", timeout=30) as r:
            caller = str(ipaddress.IPv4Address(r.read().decode().strip()))
        identity = self.base()
        refs = self.push(targets, build)
        for t in targets:
            self.arm("put", t, self.body(t, refs[t.tag], identity, caller))
        for t in targets:
            for _ in range(120):
                state = self.arm("get", t)["properties"]["provisioningState"]
                if state in ("Succeeded", "Failed", "Canceled"):
                    break
                time.sleep(5)
            if state != "Succeeded":
                raise SystemExit(f"{t.tag}: {state}; see `az containerapp revision list -g {GROUP} -n hello-{t.tag}`")
            print(f"{t.tag}: {self.url(t)}", flush=True)

    def url(self, t: Target) -> str:
        app = self.arm("get", t, check=False)
        if not app:
            raise SystemExit(f"{t.tag} is not deployed: run `make apply TARGET={t.tag}`")
        return "https://" + app["properties"]["configuration"]["ingress"]["fqdn"]

    def run(self, t: Target, body: dict) -> dict:
        headers = {"Content-Type": "application/json"}
        request = urllib.request.Request(self.url(t) + "/run", json.dumps(body).encode(), headers)
        with urllib.request.urlopen(request, timeout=300) as r:
            return json.load(r)

    def destroy(self, targets: list[Target], everything: bool) -> None:
        """Delete the apps; with every azure tag selected, the resource group. The Foundry account is kept."""
        if not az("group", "exists", "-n", GROUP):
            return
        if not everything:
            for t in targets:
                if self.arm("get", t, check=False):
                    self.arm("delete", t)
                    print(f"deleted hello-{t.tag}")
            return
        if identity := az("identity", "show", "-g", GROUP, "-n", IDENTITY, check=False):
            scope = foundry(self.foundry_group)["id"]
            az("role", "assignment", "delete", "--assignee", identity["principalId"], "--scope", scope)
        az("group", "delete", "-n", GROUP, "--yes")
        print(f"deleted {GROUP}")
