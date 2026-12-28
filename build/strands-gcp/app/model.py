"""Gemini on Vertex AI. The project is GOOGLE_CLOUD_PROJECT."""

import os

from strands.models.gemini import GeminiModel


def make_model(model: str, location: str):
    client = {"vertexai": True, "project": os.environ["GOOGLE_CLOUD_PROJECT"], "location": location}
    return GeminiModel(client_args=client, model_id=model)
