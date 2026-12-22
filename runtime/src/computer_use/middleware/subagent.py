"""Subagent turns: steering, message logging, and the hand-over at the model call limit. Desktop tasks add approvals,
takeover and reconnection (middleware.desktop)."""

import asyncio

from langchain.agents.middleware import AgentMiddleware, ModelResponse, hook_config
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, ToolMessage

from computer_use.agent.inbox import SUBAGENT, Inbox
from computer_use.agent.trajectory import Trajectory
from computer_use.middleware.common import prune_screenshots
from computer_use.middleware.limits import FitRequest, fit
from computer_use.prompts import notes
from computer_use.tools.plan import FINISH_STEP


def closing(message: AIMessage | None) -> str | None:
    """The final reply in a lone finish_step call (tools.plan), if any."""
    calls = message.tool_calls if message is not None else []
    reply = calls[0]["args"].get("reply") if len(calls) == 1 and calls[0]["name"] == FINISH_STEP else None
    return reply.strip() or None if isinstance(reply, str) else None


def read_before_ending(message: AIMessage, inbox: Inbox) -> dict | None:
    """Send an ending reply back to the model if steering messages remain unread."""
    if not message.tool_calls and inbox.unread(SUBAGENT):
        return {"jump_to": "model"}
    return None


class SubagentMiddleware(AgentMiddleware):
    """Passes in the main agent's messages before each model call and before the agent ends, and logs every
    message."""

    def __init__(self, log: Trajectory, inbox: Inbox):
        super().__init__()
        self.log = log
        self.inbox = inbox
        self.last: AIMessage | None = None  # the agent's own, not a closing message the runtime added
        self.stopped: str | None = None  # why a guard ended the task, if it did

    def closes(self) -> bool:
        """Whether the last turn ended the task and no main-agent message is unread."""
        return closing(self.last) is not None and not self.inbox.unread(SUBAGENT)

    @hook_config(can_jump_to=["end"])
    async def abefore_model(self, state, runtime) -> dict | None:
        if self.closes():
            return {"jump_to": "end"}
        sent = self.inbox.take(SUBAGENT)
        if not sent:
            return None
        message = HumanMessage(content=notes.told([each.text for each in sent]))
        await self.log.input(message)
        return {"messages": [message]}

    @hook_config(can_jump_to=["model"])
    async def aafter_model(self, state, runtime) -> dict | None:
        message = state["messages"][-1]
        if isinstance(message, AIMessage):
            self.last = message
            await self.log.model(message)
            # Pruned screenshots stay pruned, so drop them from the state too. The log keeps them.
            kept = prune_screenshots(state["messages"])
            dropped = [new for old, new in zip(state["messages"], kept) if new is not old]
            return ({"messages": dropped} if dropped else {}) | (read_before_ending(message, self.inbox) or {}) or None
        return None

    async def awrap_model_call(self, request, handler):
        try:
            return await handler(request)
        except asyncio.CancelledError:
            self.log.cut()
            raise

    async def awrap_tool_call(self, request, handler):
        result = await self.held(request) or await handler(request)
        await self.log.action(request.tool_call, result)
        return result

    async def held(self, request) -> ToolMessage | None:
        """Why the call must not run yet, as its result, or None if it may."""
        return None


def task_fit() -> FitRequest:
    """A task's requests: earlier screenshots and viewed images pruned, as aafter_model drops them from the state too,
    then the oldest steps dropped if still too large."""
    async def shape(messages: list[BaseMessage], room: int) -> list[BaseMessage]:
        return fit(prune_screenshots(messages), room, main=False)
    return FitRequest(shape)


def in_words(message: BaseMessage) -> BaseMessage:
    if not isinstance(message, AIMessage):
        return message
    return message.model_copy(update={"content": message.text, "tool_calls": [], "invalid_tool_calls": []})


class HandOverAtLimit(AgentMiddleware):
    """After `limit` model calls, one more asks for a hand-over (what the next agent needs that the screen won't show),
    then the call limit ends the task. That call's tool calls are dropped, so no step runs past the limit."""

    def __init__(self, limit: int, log: Trajectory):
        super().__init__()
        self.limit = limit
        self.log = log
        self.calls = 0
        self.asked = False

    async def abefore_model(self, state, runtime) -> dict | None:
        if self.calls < self.limit or self.asked:
            return None
        self.asked = True
        message = HumanMessage(content=notes.HAND_OVER)
        await self.log.input(message)
        return {"messages": [message]}

    async def awrap_model_call(self, request, handler):
        self.calls += 1
        response = await handler(request)
        if not self.asked:
            return response
        if isinstance(response, ModelResponse):
            return ModelResponse([in_words(each) for each in response.result], response.structured_response)
        return in_words(response)
