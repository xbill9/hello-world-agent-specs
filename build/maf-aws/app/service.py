"""What every build shares: the HTTP service around the agent, and the record of its tool calls."""

from __future__ import annotations

import functools
import inspect
import logging
import os
import time
from contextvars import ContextVar

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")

CALLS: ContextVar[list[dict]] = ContextVar("calls")


def recorded(fn):
    """The tool, with each call noted in the request that made it; frameworks see the same signature and docstring."""
    signature = inspect.signature(fn)

    @functools.wraps(fn)
    def call(*args, **kwargs):
        result = fn(*args, **kwargs)
        if (calls := CALLS.get(None)) is not None:
            calls.append({"name": fn.__name__, "args": dict(signature.bind(*args, **kwargs).arguments), "result": result})
        return result

    return call


class RunRequest(BaseModel):
    """One prompt, or the user turns of one conversation."""

    prompt: str | None = None
    turns: list[str] = []


def service(agent, tag: str, model: str) -> FastAPI:
    """/run and /invocations take a conversation and return every reply; nothing is kept between requests."""
    app = FastAPI(title=tag)

    @app.get("/ping")
    @app.get("/health")
    def health():
        # AgentCore reads `status`; Cloud Run and Container Apps read the 200.
        return {"status": "Healthy", "tag": tag, "model": model, "host": os.environ.get("AGENT_HOST", "here")}

    @app.post("/run")
    @app.post("/invocations")
    async def run(req: RunRequest):
        turns = req.turns or ([req.prompt] if req.prompt else [])
        if not turns:
            raise HTTPException(422, "send a prompt, or turns")
        calls: list[dict] = []
        CALLS.set(calls)
        t0 = time.time()
        replies = await agent.run(turns)
        return {"tag": tag, "model": model, "replies": replies, "calls": calls, "seconds": round(time.time() - t0, 3)}

    return app
