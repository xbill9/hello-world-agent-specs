"""Nova on Amazon Bedrock, through LiteLLM and its Converse route."""

from google.adk.models.lite_llm import LiteLlm


def make_model(model: str, region: str):
    return LiteLlm(model=f"bedrock/converse/{model}", aws_region_name=region)
