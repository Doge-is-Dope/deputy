"""Memory tools and system prompt section, one middleware per turn. Rules are recalled once per session, so the
prompt and its cache stay the same throughout."""

from collections.abc import Awaitable, Callable

from langchain.agents.middleware import AgentMiddleware, ModelRequest, ModelResponse
from langchain_core.messages import AIMessage

from computer_use.agent.handover import Handed
from computer_use.memory import Memory, MemoryStore
from computer_use.memory.tools import memory_tools
from computer_use.middleware.common import with_section
from computer_use.prompts.memory import REMEMBER, handed, recalled


class MemoryMiddleware(AgentMiddleware):
    """With `learn`, the agent may remember and forget rules. `told` holds the rules the session recalled."""

    def __init__(
        self, store: MemoryStore, user: str, project: str | None, thread: str, run: str, *, learn: bool,
        told: str,
    ):
        super().__init__()
        self.learn = learn
        self.tools = memory_tools(store, user, project, thread, run) if learn else []
        self.told = told

    async def awrap_model_call(
        self, request: ModelRequest, handler: Callable[[ModelRequest], Awaitable[ModelResponse]]
    ) -> ModelResponse | AIMessage:
        parts = (REMEMBER if self.learn else "", self.told)
        section = "\n".join(part for part in parts if part)
        return await handler(with_section(request, section) if section else request)


class UserMemory:
    """A session's memory, as the user allows. With `learn`, the main agent may remember and forget rules. With `use`,
    rules are recalled once, told to the main agent, and passed to tasks (agent.handover.SessionMemory)."""

    def __init__(self, store: MemoryStore, user: str, project: str | None, thread: str, *, learn: bool, use: bool):
        self.store, self.user, self.project, self.thread = store, user, project, thread
        self.learn, self.use = learn, use
        self.memories: tuple[Memory, ...] = ()  # personal and this project's, oldest first

    async def recall(self) -> bool:
        if self.use:
            listed = await self.store.list(self.user)
            self.memories = tuple(each for each in listed if each.project is None or each.project == self.project)
        return bool(self.memories)

    def middleware(self, run: str) -> list[AgentMiddleware]:
        return [MemoryMiddleware(self.store, self.user, self.project, self.thread, run, learn=self.learn,
                                 told=recalled(self.memories))]

    async def hand(self, ids: list[str]) -> Handed:
        taught = [memory for memory in self.memories if memory.id in ids]  # ignores ids the main agent wasn't told
        await self.store.used(self.user, [memory.id for memory in taught])
        return Handed(handed(taught), [{"id": memory.id, "text": memory.text} for memory in taught])
