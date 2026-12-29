"""Another agent as a tool: the model writes a request, and it goes to that agent over A2A."""

import os

import httpx
from a2a.client import ClientConfig, create_client
from a2a.helpers import get_message_text, new_text_message
from a2a.types import Role, SendMessageRequest
from google.protobuf.json_format import MessageToDict

from app.service import CALLS


def remote(name: str, description: str):
    """An async tool called `name`. The agent's address is <NAME>_URL, and its card says where to send."""

    async def ask(request: str) -> str:
        async with httpx.AsyncClient(timeout=300) as http:
            client = await create_client(os.environ[f"{name.upper()}_URL"], ClientConfig(httpx_client=http, streaming=False))
            message = new_text_message(request, role=Role.ROLE_USER)
            replies = [r.message async for r in client.send_message(SendMessageRequest(message=message)) if r.HasField("message")]
        if not replies:
            raise RuntimeError(f"{name} sent no message back")
        text = get_message_text(replies[-1])
        if (calls := CALLS.get(None)) is not None:
            behind = MessageToDict(replies[-1].metadata)
            calls.append({"name": name, "args": {"request": request}, "result": text, "remote": behind})
        return text

    ask.__name__ = ask.__qualname__ = name
    ask.__doc__ = f"""{description}

    Args:
        request (str): The whole question for this agent, in plain words.
    Returns:
        The agent's reply.
    """
    return ask
