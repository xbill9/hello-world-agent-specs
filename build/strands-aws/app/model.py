"""Nova on Amazon Bedrock, Strands' own model class."""

from strands.models.bedrock import BedrockModel


def make_model(model: str, region: str):
    return BedrockModel(model_id=model, region_name=region)
