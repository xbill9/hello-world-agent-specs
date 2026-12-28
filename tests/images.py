"""Build every image and start it with stand-in settings: imports, the model object, the tools, /health. No model call."""

import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor

from hellogen import specs
from hellogen.__main__ import BUILD, container, fetch, here_url

ENV = {"GOOGLE_CLOUD_PROJECT": "none", "FOUNDRY_ENDPOINT": "https://none.invalid", "FOUNDRY_TOKEN": "none",
       "AWS_ACCESS_KEY_ID": "none", "AWS_SECRET_ACCESS_KEY": "none", "HOST": "127.0.0.1"}  # fmt: skip


def starts(t) -> bool:
    name = f"{container(t)}-test"
    subprocess.run(["docker", "build", "-q", "-t", container(t), str(BUILD / t.tag)], check=True, stdout=subprocess.DEVNULL)
    env = [x for k, v in {**ENV, "PORT": t.port}.items() for x in ("-e", f"{k}={v}")]
    subprocess.run(["docker", "run", "-d", "--name", name, "--network", "host", *env, container(t)],
                   check=True, stdout=subprocess.DEVNULL)  # fmt: skip
    try:
        for _ in range(60):
            try:
                return fetch(here_url(t) + "/health", timeout=2)["tag"] == t.tag
            except OSError:
                time.sleep(1)
        subprocess.run(["docker", "logs", "--tail", "30", name], check=False)
        return False
    finally:
        subprocess.run(["docker", "rm", "-f", name], check=False, capture_output=True)


if __name__ == "__main__":
    targets = list(specs.load().targets.values())
    with ThreadPoolExecutor(4) as pool:
        results = dict(zip([t.tag for t in targets], pool.map(starts, targets), strict=True))
    for tag, ok in results.items():
        print(f"{tag:14} {'starts' if ok else 'FAILED'}")
    sys.exit(0 if all(results.values()) else 1)
