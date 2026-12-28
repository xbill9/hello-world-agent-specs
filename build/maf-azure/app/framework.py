"""The agent on Microsoft Agent Framework."""

from agent_framework import Agent, tool


class HelloAgent:
    def __init__(self, name, description, instruction, model, tools):
        self.agent = Agent(model, instruction, name=name, description=description, tools=[tool(t) for t in tools])

    async def run(self, turns: list[str]) -> list[str]:
        """The turns of one conversation, in a session of its own."""
        session = self.agent.create_session()
        return [(await self.agent.run(turn, session=session)).text.strip() for turn in turns]
