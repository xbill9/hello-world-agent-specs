"""The Entra ID token for Microsoft Foundry: the container app's identity, or FOUNDRY_TOKEN on this machine."""

import os
from functools import cache

SCOPE = "https://ai.azure.com/.default"


@cache
def _credential():
    from azure.identity import DefaultAzureCredential

    return DefaultAzureCredential()


def token() -> str:
    """A current token; azure-identity caches it and renews it."""
    return os.environ.get("FOUNDRY_TOKEN") or _credential().get_token(SCOPE).token


async def token_async() -> str:
    return token()
