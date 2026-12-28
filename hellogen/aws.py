"""The aws destination: one Bedrock AgentCore runtime per tag, from a code zip, calling Nova.

The runtimes speak AgentCore's HTTP protocol (port 8080, /ping and /invocations) and take only
SigV4-signed calls. AgentCore runs Python 3.14 on arm64, so the zip carries aarch64 wheels.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import sys
import time
import uuid
import zipfile
from pathlib import Path

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

from hellogen.specs import Hello, Target

ROLE = "hello-agents-agentcore"
PREFIX = "hello_"
ENTRY = """import uvicorn

from app.main import app

uvicorn.run(app, host="0.0.0.0", port=8080)
"""


def code_zip(source: Path, work: Path) -> Path:
    """The build and its pinned packages as arm64 wheels, zipped the way AgentCore reads them."""
    deps, out = work / "deps", work / "code.zip"
    shutil.rmtree(work, ignore_errors=True)
    deps.mkdir(parents=True)
    platforms = [x for p in ("manylinux2014_aarch64", "manylinux_2_28_aarch64") for x in ("--platform", p)]
    subprocess.run([sys.executable, "-m", "pip", "install", "-q", "--no-deps", "--no-warn-conflicts",
                    "--break-system-packages", "--target", str(deps), *platforms, "--implementation", "cp",
                    "--python-version", "3.14", "--only-binary=:all:", "-r", str(source / "requirements.txt")], check=True)  # fmt: skip
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:

        def add(arc: str, data: bytes) -> None:
            info = zipfile.ZipInfo(arc)
            info.external_attr, info.compress_type = 0o644 << 16, zipfile.ZIP_DEFLATED
            z.writestr(info, data)

        for root in (deps, source):
            for p in sorted(root.rglob("*") if root == deps else (root / "app").rglob("*.py")):
                if p.is_file() and "__pycache__" not in p.parts:
                    add(p.relative_to(root).as_posix(), p.read_bytes())
        add("run.py", ENTRY.encode())
    return out


class AgentCore:
    def __init__(self, hello: Hello):
        mine = [t for t in hello.targets.values() if t.host == "agentcore"]
        self.region = mine[0].dest["region"]
        self.models = sorted({t.dest["model"] for t in mine})
        self.account = boto3.client("sts", region_name=self.region).get_caller_identity()["Account"]
        self.bucket = f"hello-agents-{self.account}-{self.region}"
        self.ctl = boto3.client("bedrock-agentcore-control", region_name=self.region)
        self.s3 = boto3.client("s3", region_name=self.region)
        self.iam = boto3.client("iam")

    def runtime_name(self, t: Target) -> str:
        return PREFIX + t.tag.replace("-", "_")

    def runtimes(self) -> dict[str, dict]:
        out, token = {}, None
        while True:
            page = self.ctl.list_agent_runtimes(**({"nextToken": token} if token else {}))
            out.update({r["agentRuntimeName"]: r for r in page["agentRuntimes"] if r["agentRuntimeName"].startswith(PREFIX)})
            token = page.get("nextToken")
            if not token:
                return out

    def make_bucket(self) -> None:
        try:
            self.s3.head_bucket(Bucket=self.bucket)
        except ClientError as e:
            if e.response["Error"]["Code"] not in ("404", "NoSuchBucket"):
                raise
            where = {} if self.region == "us-east-1" else {"CreateBucketConfiguration": {"LocationConstraint": self.region}}
            self.s3.create_bucket(Bucket=self.bucket, **where)
            block = ("BlockPublicAcls", "IgnorePublicAcls", "BlockPublicPolicy", "RestrictPublicBuckets")
            self.s3.put_public_access_block(Bucket=self.bucket, PublicAccessBlockConfiguration=dict.fromkeys(block, True))

    def upload(self, t: Target, source: Path, work: Path) -> str:
        """Put the zip in S3 unless it is there; the key is a hash of what goes into it."""
        h = hashlib.sha256(ENTRY.encode())
        for p in [source / "requirements.txt", *sorted((source / "app").glob("*.py"))]:
            h.update(f"{p.name}\0{p.read_text()}\0".encode())
        key = f"code/{t.tag}-{h.hexdigest()[:16]}.zip"
        if not self.s3.list_objects_v2(Bucket=self.bucket, Prefix=key).get("KeyCount"):
            out = code_zip(source, work / t.tag)
            print(f"{t.tag}: {out.stat().st_size / 1e6:.1f} MB -> s3://{self.bucket}/{key}", flush=True)
            self.s3.upload_file(str(out), self.bucket, key)
        return key

    def policy(self) -> dict:
        """The models, logs and the code zips."""
        mine = f"{self.region}:{self.account}"

        def allow(actions: list[str], resources: list[str]) -> dict:
            return {"Effect": "Allow", "Action": actions, "Resource": resources}

        return {
            "Version": "2012-10-17",
            "Statement": [
                allow(
                    ["bedrock:InvokeModel", "bedrock:InvokeModelWithResponseStream"],
                    [f"arn:aws:bedrock:{mine}:inference-profile/{m}" for m in self.models]
                    + [f"arn:aws:bedrock:*::foundation-model/{m.split('.', 1)[1]}" for m in self.models],
                ),
                allow(
                    ["logs:CreateLogGroup", "logs:CreateLogStream", "logs:PutLogEvents",
                     "logs:DescribeLogStreams", "logs:DescribeLogGroups"],
                    [f"arn:aws:logs:{mine}:*"],
                ),
                allow(["s3:GetObject"], [f"arn:aws:s3:::{self.bucket}/*"]),
            ],
        }  # fmt: skip

    def make_role(self) -> str:
        trust = {
            "Version": "2012-10-17",
            "Statement": [
                {
                    "Effect": "Allow",
                    "Principal": {"Service": "bedrock-agentcore.amazonaws.com"},
                    "Action": "sts:AssumeRole",
                    "Condition": {"StringEquals": {"aws:SourceAccount": self.account}},
                }
            ],
        }
        created = False
        try:
            arn = self.iam.get_role(RoleName=ROLE)["Role"]["Arn"]
        except self.iam.exceptions.NoSuchEntityException:
            arn = self.iam.create_role(RoleName=ROLE, AssumeRolePolicyDocument=json.dumps(trust))["Role"]["Arn"]
            created = True
        self.iam.put_role_policy(RoleName=ROLE, PolicyName="runtime", PolicyDocument=json.dumps(self.policy()))
        if created:
            time.sleep(10)  # until AgentCore can assume a new role
        return arn

    def wait(self, rid: str) -> dict:
        for _ in range(400):
            r = self.ctl.get_agent_runtime(agentRuntimeId=rid)
            if r["status"].endswith("FAILED"):
                raise SystemExit(f"{r['agentRuntimeName']}: {r['status']}: {r.get('failureReason')}")
            if r["status"] == "READY":
                return r
            time.sleep(3)
        raise SystemExit(f"{rid}: not READY after 20 minutes")

    def runtime_spec(self, key: str, role: str) -> dict:
        source = {"s3": {"bucket": self.bucket, "prefix": key}}
        code = {"code": source, "runtime": "PYTHON_3_14", "entryPoint": ["run.py"]}
        return {
            "agentRuntimeArtifact": {"codeConfiguration": code},
            "roleArn": role,
            "networkConfiguration": {"networkMode": "PUBLIC"},
            "protocolConfiguration": {"serverProtocol": "HTTP"},
            "environmentVariables": {"AWS_REGION": self.region, "AGENT_HOST": "agentcore"},
        }

    def apply(self, targets: list[Target], build: Path, work: Path) -> None:
        self.make_bucket()
        role, have, waiting = self.make_role(), self.runtimes(), {}
        for t in targets:
            name, want = self.runtime_name(t), self.runtime_spec(self.upload(t, build / t.tag, work), role)
            if name not in have:
                waiting[t.tag] = self.ctl.create_agent_runtime(agentRuntimeName=name, **want)["agentRuntimeId"]
                continue
            rid = have[name]["agentRuntimeId"]
            now = self.wait(rid)
            if any(now.get(k) != v for k, v in want.items()):
                self.ctl.update_agent_runtime(agentRuntimeId=rid, **want)
            waiting[t.tag] = rid
        for tag, rid in waiting.items():
            r = self.wait(rid)
            print(f"{tag}: {r['agentRuntimeName']} version {r['agentRuntimeVersion']} {r['status']}", flush=True)

    def run(self, t: Target, body: dict) -> dict:
        have = self.runtimes()
        if (name := self.runtime_name(t)) not in have:
            raise SystemExit(f"{t.tag} is not deployed: run `make apply TARGET={t.tag}`")
        config = Config(read_timeout=300, retries={"total_max_attempts": 1})
        reply = boto3.client("bedrock-agentcore", region_name=self.region, config=config).invoke_agent_runtime(
            agentRuntimeArn=have[name]["agentRuntimeArn"],
            runtimeSessionId=str(uuid.uuid4()),
            contentType="application/json",
            accept="application/json",
            payload=json.dumps(body).encode(),
        )
        return json.loads(reply["response"].read())

    def destroy(self, targets: list[Target], everything: bool) -> None:
        """Delete the runtimes; with every aws tag selected, the role and the bucket too."""
        have, gone = self.runtimes(), {self.runtime_name(t) for t in targets}
        for name in gone & set(have):
            self.ctl.delete_agent_runtime(agentRuntimeId=have[name]["agentRuntimeId"])
            print(f"deleted {name}")
        while gone & set(self.runtimes()):
            time.sleep(3)
        if not everything:
            return
        try:
            self.iam.delete_role_policy(RoleName=ROLE, PolicyName="runtime")
            self.iam.delete_role(RoleName=ROLE)
            print(f"deleted role {ROLE}")
        except self.iam.exceptions.NoSuchEntityException:
            pass
        try:
            for o in self.s3.list_objects_v2(Bucket=self.bucket).get("Contents", []):
                self.s3.delete_object(Bucket=self.bucket, Key=o["Key"])
            self.s3.delete_bucket(Bucket=self.bucket)
            print(f"deleted bucket {self.bucket}")
        except self.s3.exceptions.NoSuchBucket:
            pass
