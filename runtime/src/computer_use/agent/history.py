"""Reads recorded runs back: model messages, task outcomes and summaries of a conversation's history."""

import json
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field

from langchain_core.messages import AIMessage, BaseMessage, ToolMessage, messages_from_dict

from computer_use.events import shown_args
from computer_use.storage import MAIN, TASK, TURN, Event, RunSummary, Runs, Thread, supported


async def has_title(store: Runs, thread: Thread) -> bool:
    return any(summary.title is not None for summary in await store.runs(thread))


async def can_continue(store: Runs, thread: Thread) -> bool:
    return await store.thread(thread) == thread


def in_call_order(items: list[BaseMessage]) -> list[BaseMessage]:
    """Tool results, logged as they finish, reordered to match their calls."""
    result = items.copy()
    for index, each in enumerate(result):
        if isinstance(each, AIMessage) and len(each.tool_calls) > 1:
            order = {call["id"]: number for number, call in enumerate(each.tool_calls)}
            end = index + 1
            while end < len(result) and isinstance(result[end], ToolMessage):
                end += 1
            result[index + 1:end] = sorted(
                result[index + 1:end], key=lambda tool: order.get(tool.tool_call_id, 0)
            )
    return result


@dataclass(frozen=True)
class Log:
    """One run as read: all of a turn's events, or a task's without its messages."""

    summary: RunSummary
    events: list[Event]


async def read_logs(store: Runs, thread: Thread) -> list[Log]:
    """Every run, oldest first. Task messages are left out: resuming only needs the main agent's."""
    return [Log(summary, await store.events(summary.id, messages=summary.kind == TURN))
            for summary in await store.runs(thread)]


@dataclass(frozen=True)
class Earlier:
    """What a new session needs to resume a conversation, from one read of its logs."""

    logs: Sequence[Log] = ()
    messages: list[BaseMessage] = field(default_factory=list)  # every message the main agent saw
    untold: Sequence[dict] = ()  # stopped tasks the main agent was never told about
    project: str | None = None


async def take_up(store: Runs, thread: Thread) -> Earlier:
    """Raises ValueError if the conversation is missing or uses an unsupported log format."""
    logs = await read_logs(store, thread)
    first = next((log for log in logs if log.summary.id == thread), None)
    if first is None or not supported(first.events) or first.events[0]["thread"] != thread:
        raise ValueError(f"conversation {thread} is missing or uses an unsupported log format")
    return Earlier(logs, messages_of(logs), untold(logs), logs[0].summary.project)


async def load_conversation(store: Runs, thread: Thread) -> list[BaseMessage]:
    return messages_of(await read_logs(store, thread))


def messages_of(logs: Iterable[Log]) -> list[BaseMessage]:
    """Every message the main agent saw, oldest first, with media named rather than loaded."""
    placed = messages_from_dict([
        event["message"]
        for log in logs if log.summary.kind == TURN
        for event in log.events if event.get("agent") == MAIN and "message" in event
    ])
    return in_call_order(placed)


def untold(logs: Iterable[Log]) -> list[dict]:
    """Stopped tasks the main agent wasn't told about: a stop ended their session, the user stopped one and the
    session ended before the main agent heard, or the runtime died (`open`: the log has no end). Each is its log's
    start event plus `open` and `by`. Matched by log or by id within its session, since each session numbers tasks
    from t1 and the stop is reported in a later session."""
    told, stopped = set(), []
    for log in logs:
        events = log.events
        if not supported(events):
            continue
        start = events[0]
        if start["kind"] == TASK:
            end = next((event for event in events if event["type"] == "end"), None)
            if end is None or end["stop_reason"] == "stopped":
                stopped.append({**start, "open": end is None, "by": (end or {}).get("by")})
            continue
        for event in events:
            if event.get("agent") != MAIN:
                continue
            runtime = event.get("message", {}).get("data", {}).get("additional_kwargs", {}).get("runtime", {})
            if event["type"] == "input" and runtime.get("record"):
                told.add(runtime["record"])
            elif event["type"] == "input" and runtime.get("id"):
                told.add((start["session"], runtime["id"]))
            if event["type"] == "action" and event["tool"] == "stop_task" and event["status"] == "success":
                told.add((start["session"], event["args"].get("task_id")))
    return [task for task in stopped if task["run"] not in told and (task["session"], task["id"]) not in told]


def action_lines(events: Iterable[dict]) -> list[str]:
    """One line per action of a task's agent and per user takeover, so the main agent learns the user's
    corrections. A call with no result (the run died mid-action) is left out; the next screenshot shows if it ran."""
    lines, thought, reviewed, declined = [], "", set(), {}
    for event in events:
        if event.get("agent") == MAIN:
            continue
        if event["type"] == "model":
            thought = " ".join(event["text"].split())
        elif event["type"] == "decision" and event.get("by") == "auto":
            reviewed.add(event["id"])
        elif event["type"] == "decision" and event.get("outcome") == "declined":
            declined[event["id"]] = " ".join((event.get("note") or "").split())
        elif event["type"] == "note" and event.get("code") == "controlReturned":
            lines.append(f"The user had the desktop for {event['data'].get('seconds', 0):.0f} seconds, then gave it back.")
        elif event["type"] == "action":
            args = json.dumps(shown_args(event["args"]), ensure_ascii=False)[:200]
            asked = ""
            if event["args"].get("needs_confirmation") is True:
                who = "auto review let it through" if event.get("id") in reviewed else "asked the user to approve"
                asked = f" ({who}: {event['args'].get('consequence')})"
            if event["tool"] == "computer_batch":
                # A batch can stop partway: keep every reported step and the unsent suffix.
                outcome = " | ".join(
                    line[:200] for line in (event["result"] or "").splitlines()
                    if line and not line.startswith("Screen ")
                )
            elif event.get("id") in declined:
                note = declined[event["id"]]
                outcome = "the user declined it" + (f", saying: {note}" if note else ", saying nothing")
            else:
                outcome = (event["result"] or "").split("\n", 1)[0][:200]
            said = f"{thought} -> " if thought else ""
            lines.append(f"{said}{event['tool']} {args}{asked} -> {event['status']}: {outcome}")
            thought = ""
    return lines


def user_messages(events: list[dict]) -> list[str]:
    start = events[0] if events and events[0]["type"] == "start" else {}
    return [*([start["goal"]] if start.get("goal") else []), *(event["text"] for event in events if event["type"] == "message")]


def tasks(events: list[dict]) -> list[dict]:
    """Completed tasks, oldest first, from the runtime's task-ended inputs."""
    return [
        {"agent": runtime["agent"], "task": runtime["brief"], **runtime["artifact"]}
        for event in events
        if event.get("agent") == MAIN and event["type"] == "input"
        and (runtime := event["message"]["data"].get("additional_kwargs", {}).get("runtime", {}))
        and runtime.get("event") == "task_ended"
    ]
