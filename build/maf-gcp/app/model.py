"""Gemini on Vertex AI. The project is GOOGLE_CLOUD_PROJECT."""

import os

from agent_framework_gemini import GeminiChatClient


def make_model(model: str, location: str):
    return GeminiChatClient(model=model, vertexai=True, project=os.environ["GOOGLE_CLOUD_PROJECT"], location=location)
