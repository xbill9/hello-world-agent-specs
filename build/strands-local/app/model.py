"""Gemma 4 on llama.cpp's OpenAI-compatible server."""

from strands.models.openai import OpenAIModel


def _said_something(event: dict) -> bool:
    text = event.get("contentBlockDelta", {}).get("delta", {}).get("text") or ""
    return bool(text.strip()) or "toolUse" in event.get("contentBlockStart", {}).get("start", {})


class RetryEmpty(OpenAIModel):
    """OpenAIModel that asks again when a turn comes back with no text and no tool call."""

    def __init__(self, retry_empty: int, **kwargs):
        super().__init__(**kwargs)
        self.retry_empty = retry_empty

    async def stream(self, *args, **kwargs):
        for attempt in range(self.retry_empty + 1):
            events = [e async for e in super().stream(*args, **kwargs)]
            if attempt == self.retry_empty or any(map(_said_something, events)):
                for e in events:
                    yield e
                return


def make_model(model: str, url: str, retry_empty: int = 0):
    # llama-server checks no key; the OpenAI client needs one set.
    return RetryEmpty(retry_empty, client_args={"base_url": url, "api_key": "local"}, model_id=model)
