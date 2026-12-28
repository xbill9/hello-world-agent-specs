"""What the deployers would send, without sending it: callers are restricted and names are valid."""

import json
import unittest
from pathlib import Path
from unittest import mock

from hellogen import aws, azure, gcp, specs

HELLO = specs.load()


class Gcp(unittest.TestCase):
    def test_services_are_private_and_run_as_their_own_account(self):
        sent = []
        with (
            mock.patch.object(gcp, "gcloud", lambda *a, **k: sent.append(a) or "https://x"),
            mock.patch.object(gcp, "project", lambda: "p"),
        ):
            gcp.CloudRun(HELLO).apply(HELLO.select("gcp"), Path("build"), Path("work"))
        deploys = [a for a in sent if a[:2] == ("run", "deploy")]
        self.assertEqual([a[2] for a in deploys], ["hello-adk-gcp", "hello-strands-gcp", "hello-maf-gcp"])
        for a in deploys:
            self.assertIn("--no-allow-unauthenticated", a)
            self.assertIn("hello-agents@p.iam.gserviceaccount.com", a)


class Aws(unittest.TestCase):
    def setUp(self):
        self.core = aws.AgentCore.__new__(aws.AgentCore)
        self.core.region, self.core.account, self.core.bucket = "us-east-1", "1", "b"
        self.core.models = ["us.amazon.nova-2-lite-v1:0"]

    def test_names_are_valid_for_agentcore(self):
        for t in HELLO.select("aws"):
            self.assertRegex(self.core.runtime_name(t), r"^hello_[a-z]+_aws$")

    def test_role_reaches_only_the_model_logs_and_code(self):
        statements = self.core.policy()["Statement"]
        self.assertEqual({a.split(":")[0] for s in statements for a in s["Action"]}, {"bedrock", "logs", "s3"})
        self.assertIn("arn:aws:bedrock:*::foundation-model/amazon.nova-2-lite-v1:0", statements[0]["Resource"])
        self.assertNotIn("*", [r for s in statements for r in s["Resource"]])


class Azure(unittest.TestCase):
    def test_ingress_takes_one_address(self):
        apps = azure.ContainerApps.__new__(azure.ContainerApps)
        apps.where, apps.foundry_group, apps.registry, apps.scope = "eastus2", "g", "r", "/s"
        with mock.patch.object(azure, "endpoint", lambda g: "https://f"):
            body = apps.body(HELLO.targets["maf-azure"], "image", {"id": "i", "clientId": "c"}, "192.0.2.1")
        ingress = body["properties"]["configuration"]["ingress"]
        self.assertEqual([r["ipAddressRange"] for r in ingress["ipSecurityRestrictions"]], ["192.0.2.1/32"])
        self.assertNotIn("TOKEN", json.dumps(body))


if __name__ == "__main__":
    unittest.main()
