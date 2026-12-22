"""Last check before a model call: every agent's request fits within INPUT_LIMIT (FitRequest). History stays
intact in the graph and in the log."""

from collections.abc import Awaitable, Callable

from langchain.agents.middleware import AgentMiddleware
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, ToolMessage

from computer_use.budget import INPUT_LIMIT, message_tokens, tool_tokens
from computer_use.prompts import notes
from computer_use.tools.plan import WRITE_PLAN


class ContextOverflow(Exception):
    failure_code = "E-MODEL-REQUEST"


def runtime_event(message: BaseMessage) -> str | None:
    return message.additional_kwargs.get("runtime", {}).get("event")


def pending_count(messages: list[BaseMessage], stops: tuple[str, ...] = ()) -> int:
    """Everything since the last model call or interruption, including parallel tool results."""
    for count, message in enumerate(reversed(messages)):
        if isinstance(message, AIMessage) or runtime_event(message) in stops:
            return count
    return len(messages)


def latest_state(messages: list[BaseMessage]) -> tuple[ToolMessage | None, BaseMessage | None]:
    """The successful plan and computer list, kept when trimming."""
    plan = next((m for m in reversed(messages) if isinstance(m, ToolMessage)
                 and m.name == WRITE_PLAN and m.status == "success"), None)
    computers = next((m for m in reversed(messages) if runtime_event(m) == "computers"), None)
    return plan, computers


def fit(messages: list[BaseMessage], limit: int, *, main: bool, pending: int | None = None) -> list[BaseMessage]:
    """Bound the request at `limit`, a hard limit: summaries do the everyday shrinking. Drop whole exchanges oldest
    first, then shorten long results, then drop earlier user messages; refuse if that is not enough. Removal stops
    only where the total removed crosses a multiple of a quarter of the limit, so consecutive calls send the same
    prefix until the next crossing. The latest request, unread messages, the summary and a task's steering always
    stay."""
    costs = [message_tokens(message) for message in messages]
    total = sum(costs)
    if total <= limit:
        return messages
    marker = HumanMessage(content=notes.HISTORY_TRIMMED if main else notes.TASK_TRIMMED)
    limit -= message_tokens(marker)
    # A model call and its parallel results are one group; any other message is a group of its own.
    starts = [i for i, m in enumerate(messages) if not isinstance(m, ToolMessage)]
    groups = list(zip(starts, [*starts[1:], len(messages)]))
    unread = len(messages) - (pending_count(messages) if pending is None else pending)
    # Results not yet read mean the turn is under way: its request stays, and the call that asked for them.
    working = 0 < unread < len(messages) and isinstance(messages[unread], ToolMessage)
    unread -= working
    users = [i for i in starts if isinstance(messages[i], HumanMessage) and "runtime" not in messages[i].additional_kwargs]
    fresh = [i for i in users if i >= unread]
    users = [i for i in users if i < unread]
    required = {starts[-1]}
    if not main:  # a task's steering comes as messages to its agent, all kept
        required.update(i for i in starts if isinstance(messages[i], HumanMessage))
    else:
        required.update(i for i in starts if runtime_event(messages[i]) == "compacted")
        if working or not fresh:
            required.update(users[-1:])
    plan, computers = latest_state(messages) if main else (None, None)
    kept: list[BaseMessage | None] = list(messages)
    batch = max(1, (limit + message_tokens(marker)) // 4)
    freed = 0

    def drop(chosen: list[tuple[int, int]]) -> bool:
        """Drop groups in order until the rest fits at a batch crossing; whether it fits."""
        nonlocal total, freed
        for start, end in chosen:
            size = sum(costs[start:end])
            for i in range(start, end):
                kept[i] = None
            total -= size
            freed += size
            if total <= limit and freed // batch > (freed - size) // batch:
                return True
        return total <= limit

    def keeps(start: int, end: int) -> bool:
        return (start in required or start >= unread or messages[start] is computers
                or any(m is plan for m in messages[start:end]))

    exchanges = [(start, end) for start, end in groups if not keeps(start, end) and start not in users]
    if not drop(exchanges):
        total = shorten(kept, costs, total, limit, main, unread)
        if total > limit:
            earlier = [(start, end) for start, end in groups if start in users and not keeps(start, end)]
            last = [(start, end) for start, end in groups
                    if start not in required and start < unread and kept[start] is not None and keeps(start, end)]
            if not drop(earlier) and not drop(last):
                # Refuse rather than send an oversized request or drop the user's latest words.
                raise ContextOverflow(notes.REQUEST_TOO_LARGE)
    sent = [m for m in kept if m is not None]
    return [marker, *sent] if len(sent) < len(messages) else sent


def without_uploads(message: BaseMessage) -> BaseMessage:
    # The first block is the user's verbatim text. All later blocks are uploads.
    content = [message.content[0], {"type": "text", "text": notes.UPLOADS_TRIMMED}]
    return message.model_copy(update={"content": content})


def excerpt(text: str, width: int, notice: str) -> str:
    """The text's first and last `width` characters around a notice, or the text with it if short."""
    return text[:width] + notice + text[-width:] if len(text) > 2 * width else text + notice


def shorten(messages: list[BaseMessage | None], costs: list[int], total: int, limit: int, main: bool,
            unread: int) -> int:
    """Cut results and runtime messages to their ends, and earlier messages' uploads to a note, until the total fits:
    read ones before unread ones, largest first. Returns the new total."""
    order = sorted((i for i, m in enumerate(messages) if m is not None), key=lambda i: (i >= unread, -costs[i]))
    for i in order:
        if total <= limit:
            break
        message = messages[i]
        if runtime_event(message) == "compacted":
            continue
        if isinstance(message, ToolMessage) or (isinstance(message, HumanMessage) and "runtime" in message.additional_kwargs):
            shorter = message.model_copy(update={"content": excerpt(message.text, 512, notes.TRIMMED if main else notes.TASK_TRIMMED)})
        elif main and isinstance(message, HumanMessage) and isinstance(message.content, list) and len(message.content) > 1:
            shorter = without_uploads(message)
        else:
            continue
        if (cost := message_tokens(shorter)) < costs[i]:
            total -= costs[i] - cost
            costs[i], messages[i] = cost, shorter
    return total


# Fits a request's messages into the room its system prompt and tools leave.
Shape = Callable[[list[BaseMessage], int], Awaitable[list[BaseMessage]]]


class FitRequest(AgentMiddleware):
    """Fits every request within INPUT_LIMIT: `shape` fits the messages into what the system prompt and tools leave.
    After whatever adds to the system prompt (skills, memory, the date), so that text counts too."""

    def __init__(self, shape: Shape):
        super().__init__()
        self.shape = shape
        self.schema_cost: int | None = None  # the tools stay the same for a turn or a task

    async def awrap_model_call(self, request, handler):
        if self.schema_cost is None:
            self.schema_cost = tool_tokens(request.tools)
        room = INPUT_LIMIT - message_tokens(request.system_message) - self.schema_cost
        return await handler(request.override(messages=await self.shape(request.messages, room)))
