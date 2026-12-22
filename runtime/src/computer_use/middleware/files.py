"""Moves a computer task's files once its computer can, when it could not as the task started."""

from collections.abc import Awaitable, Callable

from langchain.agents.middleware import AgentMiddleware
from langchain_core.messages import HumanMessage

from computer_use.agent.trajectory import Trajectory
from computer_use.dropoff import NotYet


class FilesMiddleware(AgentMiddleware):
    """Tries `move` before each model call until it does not raise NotYet, then tells the agent what it returned."""

    def __init__(self, move: Callable[[], Awaitable[str]], log: Trajectory):
        super().__init__()
        self.move = move
        self.log = log
        self.moved = False

    async def abefore_model(self, state, runtime) -> dict | None:
        if self.moved:
            return None
        try:
            told = await self.move()
        except NotYet:
            return None
        self.moved = True
        message = HumanMessage(content=told)
        await self.log.input(message)
        return {"messages": [message]}
