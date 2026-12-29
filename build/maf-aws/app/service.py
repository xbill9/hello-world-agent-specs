"""What every build shares: the agent over HTTP and A2A, and the record of its tool calls."""

from __future__ import annotations

import functools
import inspect
import logging
import os
import time
from contextvars import ContextVar

from a2a.helpers import new_text_message
from a2a.server.agent_execution import AgentExecutor
from a2a.server.request_handlers import DefaultRequestHandler
from a2a.server.routes import add_a2a_routes_to_fastapi, create_agent_card_routes, create_jsonrpc_routes
from a2a.server.tasks import InMemoryTaskStore
from a2a.types import AgentCapabilities, AgentCard, AgentInterface, AgentSkill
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


def a2a_app(converse, name: str, description: str) -> FastAPI:
    """The agent over A2A: each message is a conversation of its own, answered with one message.

    The reply's metadata holds what /run returns, so a caller can record which tools ran behind it.
    """

    class Executor(AgentExecutor):
        async def execute(self, context, event_queue):
            result = await converse([context.get_user_input()])
            message = new_text_message(result.pop("replies")[0], context_id=context.context_id)
            message.metadata.update(result)
            await event_queue.enqueue_event(message)

        async def cancel(self, context, event_queue):
            raise NotImplementedError("a reply is one message; there is no task to cancel")

    url = os.environ.get("APP_URL", f"http://127.0.0.1:{os.environ.get('PORT', '8080')}").rstrip("/")
    card = AgentCard(
        name=name,
        description=description,
        version="1.0.0",
        default_input_modes=["text"],
        default_output_modes=["text"],
        capabilities=AgentCapabilities(streaming=False),
        supported_interfaces=[AgentInterface(url=f"{url}/a2a/", protocol_binding="JSONRPC", protocol_version="1.0")],
        skills=[AgentSkill(id=name, name=name, description=description, tags=[name])],
    )
    handler = DefaultRequestHandler(agent_executor=Executor(), task_store=InMemoryTaskStore(), agent_card=card)
    app = FastAPI()
    add_a2a_routes_to_fastapi(
        app, agent_card_routes=create_agent_card_routes(card), jsonrpc_routes=create_jsonrpc_routes(handler, "/")
    )
    return app


def service(agent, name: str, description: str, tag: str, model: str) -> FastAPI:
    """/run and /invocations take a conversation and return every reply; /a2a takes A2A. Nothing is kept between requests."""
    app = FastAPI(title=tag)

    async def converse(turns: list[str]) -> dict:
        calls: list[dict] = []
        CALLS.set(calls)
        t0 = time.time()
        replies = await agent.run(turns)
        seconds = round(time.time() - t0, 3)
        return {"agent": name, "tag": tag, "model": model, "replies": replies, "calls": calls, "seconds": seconds}

    app.mount("/a2a", a2a_app(converse, name, description))

    @app.get("/ping")
    @app.get("/health")
    def health():
        # AgentCore reads `status`; Cloud Run and Container Apps read the 200.
        return {"status": "Healthy", "agent": name, "tag": tag, "model": model, "host": os.environ.get("AGENT_HOST", "here")}

    @app.post("/run")
    @app.post("/invocations")
    async def run(req: RunRequest):
        turns = req.turns or ([req.prompt] if req.prompt else [])
        if not turns:
            raise HTTPException(422, "send a prompt, or turns")
        return await converse(turns)

    return app
