"""The gcp destination: one private Cloud Run service per tag, calling Gemini on Vertex AI."""

from __future__ import annotations

import json
import os
import subprocess
import urllib.request
from pathlib import Path

from hellogen.specs import Hello, Target

ACCOUNT = "hello-agents"


def gcloud(*args: str, check: bool = True) -> str | None:
    res = subprocess.run(["gcloud", *args, "--quiet"], text=True, capture_output=True, check=False)
    if res.returncode:
        if check:
            raise SystemExit(f"gcloud {' '.join(args[:4])} failed:\n{res.stderr[-3000:]}")
        return None
    return res.stdout.strip()


def project() -> str:
    found = os.environ.get("GOOGLE_CLOUD_PROJECT") or gcloud("config", "get-value", "project")
    if not found:
        raise SystemExit("set GOOGLE_CLOUD_PROJECT, or `gcloud config set project`")
    return found


class CloudRun:
    def __init__(self, hello: Hello):
        self.project = project()
        self.email = f"{ACCOUNT}@{self.project}.iam.gserviceaccount.com"

    def service(self, t: Target) -> str:
        return f"hello-{t.tag}"

    def on(self, t: Target) -> list[str]:
        return ["--project", self.project, "--region", t.dest["region"]]

    def make_account(self) -> None:
        """The services' own identity, which may call Vertex AI and nothing else."""
        if gcloud("iam", "service-accounts", "describe", self.email, "--project", self.project, check=False) is None:
            gcloud("iam", "service-accounts", "create", ACCOUNT, "--project", self.project)
        gcloud("projects", "add-iam-policy-binding", self.project, "--member", f"serviceAccount:{self.email}",
               "--role", "roles/aiplatform.user", "--condition", "None")  # fmt: skip

    def apply(self, targets: list[Target], build: Path, work: Path) -> None:
        self.make_account()
        for t in targets:
            gcloud("run", "deploy", self.service(t), *self.on(t), "--source", str(build / t.tag),
                   "--service-account", self.email, "--no-allow-unauthenticated", "--max-instances", "1",
                   "--memory", "1Gi", "--set-env-vars", f"GOOGLE_CLOUD_PROJECT={self.project},AGENT_HOST=cloud-run")  # fmt: skip
            print(f"{t.tag}: {self.url(t)}", flush=True)

    def url(self, t: Target) -> str:
        found = gcloud("run", "services", "describe", self.service(t), *self.on(t), "--format", "value(status.url)", check=False)
        if not found:
            raise SystemExit(f"{t.tag} is not deployed: run `make apply TARGET={t.tag}`")
        return found

    def run(self, t: Target, body: dict) -> dict:
        headers = {"Content-Type": "application/json", "Authorization": f"Bearer {gcloud('auth', 'print-identity-token')}"}
        request = urllib.request.Request(self.url(t) + "/run", json.dumps(body).encode(), headers)
        with urllib.request.urlopen(request, timeout=300) as r:
            return json.load(r)

    def destroy(self, targets: list[Target], everything: bool) -> None:
        """Delete the services; with every gcp tag selected, their service account and its role too."""
        for t in targets:
            if gcloud("run", "services", "describe", self.service(t), *self.on(t), check=False) is not None:
                gcloud("run", "services", "delete", self.service(t), *self.on(t))
                print(f"deleted {self.service(t)}")
        if everything and gcloud("iam", "service-accounts", "describe", self.email, "--project", self.project, check=False):
            gcloud("projects", "remove-iam-policy-binding", self.project, "--member", f"serviceAccount:{self.email}",
                   "--role", "roles/aiplatform.user", "--condition", "None")  # fmt: skip
            gcloud("iam", "service-accounts", "delete", self.email, "--project", self.project)
            print(f"deleted {self.email}")
