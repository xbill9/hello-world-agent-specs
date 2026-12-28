"""Nova on Amazon Bedrock."""

import boto3
from agent_framework_bedrock import BedrockChatClient


def make_model(model: str, region: str):
    # A session, so credentials come from boto3's usual chain (~/.aws here, the role on AgentCore).
    return BedrockChatClient(model=model, region=region, boto3_session=boto3.Session(region_name=region))
