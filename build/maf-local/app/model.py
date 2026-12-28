"""Gemma 4 on llama.cpp's OpenAI-compatible server."""

from agent_framework import ChatMiddleware
from agent_framework_openai import OpenAIChatCompletionClient


def _said_something(response) -> bool:
    contents = [c for m in getattr(response, "messages", None) or [] for c in m.contents or []]
    return any(c.type == "function_call" or (c.type == "text" and (c.text or "").strip()) for c in contents)


class RetryEmpty(ChatMiddleware):
    """Asks again when a turn comes back with no text and no tool call."""

    def __init__(self, retries: int):
        self.retries = retries

    async def process(self, context, call_next):
        for _ in range(self.retries + 1):
            context.result = None
            await call_next()
            if context.stream or _said_something(context.result):
                return


def make_model(model: str, url: str, retry_empty: int = 0):
    # llama-server checks no key; the OpenAI client needs one set.
    return OpenAIChatCompletionClient(model=model, base_url=url, api_key="local", middleware=[RetryEmpty(retry_empty)])
