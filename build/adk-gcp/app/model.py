"""Gemini on Vertex AI, ADK's own model class. The project is GOOGLE_CLOUD_PROJECT."""

import os

from google.adk.models import Gemini


def make_model(model: str, location: str):
    client = {"vertexai": True, "project": os.environ["GOOGLE_CLOUD_PROJECT"], "location": location}
    return Gemini(model=model, client_kwargs=client)
