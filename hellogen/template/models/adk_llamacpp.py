"""Gemma 4 on llama.cpp's OpenAI-compatible server, through LiteLLM."""

from google.adk.models.lite_llm import LiteLlm


class RetryEmpty(LiteLlm):
    """LiteLlm that asks again when a turn comes back with no text and no tool call."""

    retry_empty: int = 0

    async def generate_content_async(self, llm_request, stream=False):
        for attempt in range(self.retry_empty + 1):
            responses = [r async for r in super().generate_content_async(llm_request, stream=stream)]
            parts = [p for r in responses if r.content for p in r.content.parts or []]
            if attempt == self.retry_empty or any((p.text or "").strip() or p.function_call for p in parts):
                for r in responses:
                    yield r
                return


def make_model(model: str, url: str, retry_empty: int = 0):
    # llama-server checks no key; LiteLLM needs one set.
    return RetryEmpty(model=f"openai/{model}", api_base=url, api_key="local", retry_empty=retry_empty)
