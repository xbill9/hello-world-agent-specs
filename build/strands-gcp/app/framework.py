"""The agent on Strands Agents."""

from strands import Agent, tool


class HelloAgent:
    def __init__(self, name, description, instruction, model, tools):
        self.config = {"name": name, "description": description, "system_prompt": instruction, "model": model}
        self.tools = [tool(t) for t in tools]

    async def run(self, turns: list[str]) -> list[str]:
        """The turns of one conversation: a Strands agent holds its history, so each gets a new one."""
        agent = Agent(**self.config, tools=self.tools, callback_handler=None)
        return [str(await agent.invoke_async(turn)).strip() for turn in turns]
