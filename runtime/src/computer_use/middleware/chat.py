"""Main-agent middleware: passes in mid-turn messages and task reports, notes named computers, limits task starts,
and logs every message. Summaries and what each call is sent are middleware.context's."""

import asyncio
from collections.abc import Awaitable, Callable, Sequence

from langchain.agents.middleware import AgentMiddleware, hook_config
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.tools import BaseTool
from langchain_core.utils.function_calling import convert_to_openai_tool

from computer_use.agent.background import Background, from_user, runtime_message
from computer_use.streaming import Draft
from computer_use.agent.inbox import Inbox
from computer_use.agent.plan import MAX_STEPS
from computer_use.agent.trajectory import MAIN, Trajectory
from computer_use.middleware.common import with_section
from computer_use.prompts import notes
from computer_use.tools.ask_user import ASK_USER
from computer_use.tools.common import not_executed
from computer_use.tools.plan import WRITE_PLAN
from computer_use.tools.tasks import START_TASK, STOP_TASK, TELL_TASK

# One round of task starts plus one retry per plan step (or per message without a plan). Only rounds started while no
# task runs count, so work larger than the task limit can still be spread out.
ROUNDS_PER_STEP = 2


# Describes the saved computers a message names by id, or None if it names none.
Named = Callable[[Sequence[str]], Awaitable[str | None]]


async def named_note(named: Named | None, computers: Sequence[str]) -> HumanMessage | None:
    said = await named(computers) if named is not None and computers else None
    return runtime_message(said, "computers_named") if said else None


def over_limit(request, idle: set[str]) -> ToolMessage | None:
    """A refusal once the latest message has used its ROUNDS_PER_STEP rounds per step of the latest plan (one written
    in this reply included). Only replies written while no task ran (`idle`) count."""
    if request.tool_call["name"] != START_TASK:
        return None
    messages = request.state["messages"]
    latest = next(index for index in range(len(messages) - 1, -1, -1) if from_user(messages[index]))
    steps, rounds = 1, 0
    for index, message in enumerate(messages):
        if not isinstance(message, AIMessage):
            continue
        for call in message.tool_calls:
            if call["name"] == WRITE_PLAN and isinstance(written := call["args"].get("steps"), list):
                steps = min(max(len(written), 1), MAX_STEPS)
        if index > latest and message.id in idle and any(call["name"] == START_TASK for call in message.tool_calls):
            rounds += 1
    if rounds <= ROUNDS_PER_STEP * steps:
        return None
    return not_executed(request.tool_call, notes.message_rounds(ROUNDS_PER_STEP * steps), "taskLimit")


def lost_arguments(reply: AIMessage, tools: Sequence) -> bool:
    """Whether a call came back without the arguments its tool requires. A stream can lose them all."""
    empty = {call["name"] for call in reply.tool_calls if not call["args"]}
    return any(
        isinstance(each, BaseTool) and each.name in empty
        and convert_to_openai_tool(each)["function"]["parameters"].get("required")
        for each in tools
    ) if empty else False


class RestartingDraft(AgentMiddleware):
    """Runs inside the main agent's stream retries (common.retrying_failed_streams); each try restarts the draft. Calls
    that lost their arguments get one more model call; if that loses them too, the calls fail with a reason."""

    def __init__(self, draft: Draft):
        super().__init__()
        self.draft = draft

    async def awrap_model_call(self, request, handler):
        self.draft.restart()
        response = await handler(request)
        if lost_arguments(response.result[-1], request.tools):
            self.draft.restart()
            response = await handler(request)
        return response


class ChatMiddleware(AgentMiddleware):
    """The main agent's messages in and out: brings in task reports and the user's mid-turn messages, adds the date,
    limits task starts and logs every message and step."""

    def __init__(
        self, log: Trajectory, inbox: Inbox, background: Background, given: int, draft: Draft, date: str,
        named: Named | None, idle: set[str], calls: set[asyncio.Future],
    ):
        super().__init__()
        self.log = log
        self.inbox = inbox
        self.background = background
        self.given = given  # messages the turn started with, already logged
        self.date = date  # appended after the rules and recalled memory
        self.draft = draft
        self.busy = False  # whether tasks ran at the last model call
        self.idle = idle  # see over_limit
        self.calls = calls  # task tool calls in progress, which finish even if the turn is stopped
        self.named = named

    @hook_config(can_jump_to=["end"])
    async def abefore_model(self, state, runtime) -> dict | None:
        """Inject task reports and user messages that arrived since the last call. If none arrived and the last reply
        started, told or asked something, the turn ends: there is nothing to do until a task ends or the user writes."""
        messages = [await self.log.input(message, MAIN) for message in self.background.reports()]
        sent = self.inbox.take(MAIN)
        for each in sent:
            messages.append(await self.log.input(HumanMessage(content=each.text, id=each.id), MAIN))
            if (note := await named_note(self.named, each.computers)) is not None:
                messages.append(await self.log.input(note, MAIN))
        if sent and (status := await self.background.status()) is not None:
            messages.append(await self.log.input(status, MAIN))
        if not messages:
            results = []
            for message in reversed(state["messages"]):
                if not isinstance(message, ToolMessage):
                    break
                results.append(message)
            if any(result.name in (START_TASK, TELL_TASK, ASK_USER) and result.status != "error" for result in results):
                return {"jump_to": "end"}
        return {"messages": messages} if messages else None

    async def awrap_model_call(self, request, handler):
        self.busy = self.background.running
        try:
            return await handler(with_section(request, self.date))
        except asyncio.CancelledError:
            self.log.cut()
            raise

    async def aafter_model(self, state, runtime) -> dict | None:
        for message in state["messages"][self.given:]:
            if isinstance(message, AIMessage) and message.id not in self.log.recorded:
                await self.log.model(message, MAIN)
        if isinstance(newest := state["messages"][-1], AIMessage) and not self.busy:
            self.idle.add(newest.id)
        self.draft.clear()  # same step as the log line, so the page never shows both or neither
        return None

    async def awrap_tool_call(self, request, handler):
        if request.tool_call["name"] not in (START_TASK, TELL_TASK, STOP_TASK):
            return await self.call(request, handler)
        # A stopped turn lets a task call finish and be logged, so we know whether it happened.
        call = asyncio.ensure_future(self.call(request, handler))
        self.calls.add(call)
        call.add_done_callback(self.calls.discard)
        return await asyncio.shield(call)

    async def call(self, request, handler):
        result = over_limit(request, self.idle) or await handler(request)
        return await self.log.action(request.tool_call, result, MAIN)
