"""A Microsoft Foundry deployment, through LiteLLM. FOUNDRY_ENDPOINT is the account's OpenAI address."""

import os

from google.adk.models.lite_llm import LiteLlm

from app.entra import token


def make_model(model: str):
    endpoint = os.environ["FOUNDRY_ENDPOINT"]
    return LiteLlm(model=f"azure/{model}", api_base=endpoint, api_version="2025-04-01-preview", azure_ad_token_provider=token)
