"""The agent on Agent Development Kit."""

from google.adk.agents import Agent
from google.adk.runners import InMemoryRunner
from google.genai import types


class HelloAgent:
    def __init__(self, name, description, instruction, model, tools):
        self.agent = Agent(name=name, description=description, instruction=instruction, model=model, tools=tools)

    async def run(self, turns: list[str]) -> list[str]:
        """The turns of one conversation, in a session of its own."""
        runner = InMemoryRunner(agent=self.agent, app_name="hello")
        session = await runner.session_service.create_session(app_name="hello", user_id="user")
        replies = []
        for turn in turns:
            text = ""
            message = types.Content(role="user", parts=[types.Part(text=turn)])
            async for event in runner.run_async(user_id="user", session_id=session.id, new_message=message):
                if event.error_code:
                    raise RuntimeError(f"{event.error_code}: {event.error_message}")
                if event.is_final_response() and event.content:
                    text += "".join(p.text or "" for p in event.content.parts or [] if not p.thought)
            replies.append(text.strip())
        return replies
