"""A Microsoft Foundry deployment, over its OpenAI v1 API. FOUNDRY_ENDPOINT is the account's OpenAI address."""

import os

from strands.models.openai import OpenAIModel

from app.entra import token_async


def make_model(model: str):
    client = {"base_url": f"{os.environ['FOUNDRY_ENDPOINT']}/openai/v1/", "api_key": token_async}
    return OpenAIModel(client_args=client, model_id=model)
