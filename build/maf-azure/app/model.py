"""A Microsoft Foundry deployment, over its OpenAI v1 API. FOUNDRY_ENDPOINT is the account's OpenAI address."""

import os

from agent_framework_openai import OpenAIChatCompletionClient

from app.entra import token_async


def make_model(model: str):
    return OpenAIChatCompletionClient(model=model, base_url=f"{os.environ['FOUNDRY_ENDPOINT']}/openai/v1/", api_key=token_async)
