"""Append-only run log of one main-agent turn or one task: messages, usage, actions and screenshot files. Main-agent
events carry agent="main"; a task agent's have no agent field. A thread's id is its first turn's id."""

import base64
import uuid
from collections.abc import Callable, Sequence
from typing import Unpack

from langchain_core.messages import AIMessage, BaseMessage, ToolMessage, message_to_dict

from computer_use.agent.failures import error_code
from computer_use.agent.catalog import MODELS
from computer_use.agent.usage import cost_breakdown, no_tokens, usage_of
from computer_use.events import CREATE_LINUX_COMPUTER, NoteCode, NoteData, NoteEvent, PlanSnapshot
from computer_use.replies import reply_text, web_searches, web_sources
from computer_use.storage import FORMAT, MAIN, TASK, TURN, RunId, Runs
from computer_use.tools.common import extension_of, is_media, is_screenshot

Listener = Callable[[RunId, dict], None]  # called with each event as it is written


def text_of(message) -> str:
    if isinstance(message.content, str):
        return message.content
    return "\n".join(
        block["text"] for block in message.content if isinstance(block, dict) and block.get("type") == "text"
    )


class Trajectory:
    """A run's log while it is written. Each method appends one event."""

    def __init__(self, store: Runs, run: RunId, listeners: Sequence[Listener] = ()):
        self.store = store
        self.run = run
        self.listeners = listeners
        self.actions, self.main_actions = 0, 0  # the task agent's, the main agent's
        self.cut_calls = 0  # model calls cut off by a stop, whose usage never arrived
        # Tokens by (agent name, model) in the order first used.
        self.agent_tokens: dict[tuple[str, str], dict[str, int]] = {}
        self.models: dict[str | None, str] = {}
        self.names: dict[str | None, str] = {MAIN: MAIN}
        self.recorded: set[str] = set()  # ids of messages already written
        self.thread = run  # set by start; media is stored once per conversation

    @classmethod
    async def open(cls, store: Runs, listeners: Sequence[Listener] = ()) -> "Trajectory":
        return cls(store, await store.create(), listeners)

    def _write(self, event: dict) -> None:
        event = self.store.append(self.run, event)
        for listener in self.listeners:
            listener(self.run, event)

    def _event(self, kind: str, agent: str | None, **fields) -> None:
        self._write({"type": kind, **({"agent": agent} if agent else {}), **fields})

    def start(
        self, goal: str, thread: str | None, model: str, main_model: str, computers: Sequence[str] = (),
        approvals: str = "ask", project: str | None = None, session: str | None = None, sent: float | None = None,
    ) -> None:
        """Start a turn's log. `goal` is the session's first message, or "" for a later turn. Both agents' models are
        recorded, since reasoning carries over only within a model family. `approvals` is the setting at session
        start; each `confirm` records it again. `sent` is when a message that waited for this run arrived."""
        self.thread = thread or self.run
        self._write({
            "type": "start", "v": FORMAT, "kind": TURN, "run": self.run, "thread": self.thread,
            "session": session or self.run, "goal": goal, "model": model, "main_model": main_model,
            "computers": list(computers), "approvals": approvals, "project": project, "user": self.store.user,
            **({"sent": sent} if sent is not None else {}),
        })

    def start_task(self, thread: str, session: str, parent: str, id: str, agent: str, brief: str, title: str,
                   holds: str | None = None) -> None:
        """Start a task's log. `id` is its id in the session; `holds` is what it holds (a desktop)."""
        self.thread = thread
        self._write({
            "type": "start", "v": FORMAT, "kind": TASK, "run": self.run, "thread": thread, "session": session,
            "parent": parent, "id": id, "agent": agent, "goal": brief, "title": title, "user": self.store.user,
            **({"holds": holds} if holds else {}),
        })

    async def _record[M: BaseMessage](self, message: M) -> M:
        """The message as logged: each image or file kept once in the conversation, named by its content, and the block
        left with that name in place of its bytes. A message without an id gets one first, so the graph keeps it
        instead of assigning another."""
        message.id = message.id or str(uuid.uuid4())
        self.recorded.add(message.id)
        if not isinstance(message.content, list) or not any(is_media(block) and "base64" in block for block in message.content):
            return message
        blocks = []
        for block in message.content:
            if is_media(block) and "base64" in block:
                file = await self.store.keep(self.thread, base64.b64decode(block["base64"]), extension_of(block))
                block = {key: value for key, value in block.items() if key != "base64"} | {"file": file}
            blocks.append(block)
        return message.model_copy(update={"content": blocks})

    async def input(self, message: BaseMessage, agent: str | None = None, usage: dict[str, int] | None = None) -> BaseMessage:
        """Log a message an agent was given, listing the user's attachments for the page, and the tokens of a model call
        that wrote it (a summary). Returns it as logged."""
        message = await self._record(message)
        if usage is not None:
            self._count(usage, agent)
        attached = [
            {"file": block["file"], "name": block["filename"]}
            for block in (message.content if isinstance(message.content, list) else [])
            if is_media(block) and "filename" in block
        ]
        self._event("input", agent, message=message_to_dict(message), **({"attachments": attached} if attached else {}),
                    **({"usage": usage} if usage is not None else {}))
        return message

    def uses(self, model: str, agent: str | None = None, name: str | None = None) -> None:
        """Set the model that prices an agent's tokens from now on. `name` is a subagent's settings name."""
        self.models[agent] = model
        if name:
            self.names[agent] = name

    def _count(self, usage: dict[str, int], agent: str | None) -> None:
        key = (self.names.get(agent, ""), self.models.get(agent, ""))
        by_agent = self.agent_tokens.setdefault(key, no_tokens())
        for kind, count in usage.items():
            by_agent[kind] += count

    def usage(self) -> dict[str, int]:
        return {kind: sum(tokens[kind] for tokens in self.agent_tokens.values()) for kind in no_tokens()}

    def by_agent(self) -> list[dict]:
        """Each agent's tokens per model, in first-use order, with cost (None if the price is unknown)."""
        return [
            {"agent": name, "model": model, "usage": tokens,
             "cost": cost_breakdown(tokens, MODELS[model].price) if model in MODELS else None}
            for (name, model), tokens in self.agent_tokens.items() if any(tokens.values())
        ]

    def end(self, stop_reason: str, summary: str, error: Exception | None = None, *, by: str | None = None,
            agent_stop_reason: str | None = None) -> None:
        """Log how the run ended, with tokens and cost (None if a price is unknown or a stop cut off a call)."""
        agents = self.by_agent()
        costs = [each["cost"] for each in agents]
        cost = None if self.cut_calls or None in costs else {
            kind: sum(each[kind] for each in costs) for kind in ("input", "cached", "cache_write", "output", "search")
        }
        event = {
            "type": "end", "stop_reason": stop_reason, "summary": summary,
            "usage": self.usage(), "cost": cost, "agents": agents,
        }
        if error is not None:
            event |= {"error": f"{type(error).__name__}: {error}", "error_code": error_code(error)}
        if by is not None:
            event["by"] = by
        if agent_stop_reason is not None:
            event["agent_stop_reason"] = agent_stop_reason
        self._write(event)

    def note(self, text: str, code: NoteCode | None = None, **data: Unpack[NoteData]) -> None:
        event: NoteEvent = {"type": "note", "text": text, "code": code, "data": data}
        self._write(event)

    def title(self, text: str, usage: dict[str, int], seconds: float, model: str) -> None:
        """Log the title call's result and cost, which may arrive after the run has ended."""
        price = MODELS[model].price if model in MODELS else None
        self._write({"type": "title", "text": text, "usage": usage, "seconds": round(seconds, 2),
                     "model": model, "cost": cost_breakdown(usage, price) if price else None})

    def plan(self, snapshot: PlanSnapshot) -> None:
        """Log the plan; like a title, it may arrive after the turn has ended."""
        self._write({"type": "plan", **snapshot})

    def task(self, id: str, agent: str, brief: str, title: str, record: str) -> None:
        """Log a task started from this turn. The page shows its progress from its own log, `record`."""
        self._write({"type": "task", "state": "started", "id": id, "agent": agent, "brief": brief, "title": title,
                     "record": record})

    def message(self, id: str, text: str, sent: float, computers: Sequence[str] = ()) -> None:
        """Log a message the user sent mid-run, once an agent has read it. `sent` is when it arrived."""
        self._write({"type": "message", "id": id, "text": text, "sent": sent,
                     **({"computers": list(computers)} if computers else {})})

    async def confirm(
        self, call: dict, args: dict, consequence: str, png: bytes | None, auto_review: bool = False,
    ) -> str | None:
        """Log a step awaiting approval, with the `auto_review` setting then. Returns the screenshot's file name. The
        model never saw this event, so it carries no message."""
        screenshot = await self.store.keep(self.thread, png, "png") if png is not None else None
        self._event(
            "confirm", None, id=call["id"], tool=call["name"], args=args, consequence=consequence,
            screenshot=screenshot, auto_review=auto_review,
        )
        return screenshot

    def review(self, id: str, allow: bool, review: dict) -> None:
        """Log auto review's verdict. Its tokens count as the main agent's, whose model it uses."""
        self._count(review.get("usage") or {}, MAIN)
        self._event("review", None, id=id, allow=allow, **review)

    def decision(self, id: str, outcome: str, note: str = "", by: str = "") -> None:
        """`outcome`: approved, declined or took_control. `by`: "web", "cli" or "auto" (the note is then its reason)."""
        self._event("decision", None, id=id, outcome=outcome, note=note, by=by)

    async def model(self, message: AIMessage, agent: str | None = None, cut: bool = False) -> None:
        """Log a model's reply. A partial one (`cut`) has no usage; `cut()` counted its call."""
        calls = [{"name": call["name"], "args": call["args"]} for call in message.tool_calls]
        usage = None if cut else usage_of(message)
        if usage is not None:
            self._count(usage, agent)
        record = message_to_dict(await self._record(message))
        model = {"model": self.models[agent]} if agent in self.models else {}
        queries, sources = web_searches(message), web_sources(message)
        searched = {"searches": queries, "sources": sources} if queries or sources else {}
        self._event("model", agent, text=reply_text(message), tool_calls=calls, usage=usage, **model, **searched,
                    message=record)

    def cut(self) -> None:
        """Count a call cut off by a stop. It is billed, but usage arrives only at a reply's end, so cost is unknown."""
        self.cut_calls += 1

    async def action(self, call: dict, result: ToolMessage, agent: str | None = None) -> ToolMessage:
        """Log a tool call's result. Returns it as logged."""
        # Numbered before the write, since another call in the turn can finish during it.
        if agent == MAIN:
            self.main_actions += 1
            n = self.main_actions
        else:
            self.actions += 1
            n = self.actions
        result = await self._record(result)
        content = result.content
        screenshot = next((block["file"] for block in content if is_screenshot(block)), None) if isinstance(content, list) else None
        artifact = result.artifact if isinstance(result.artifact, dict) else {}
        self._event(
            "action", agent,
            n=n,
            id=call["id"],
            tool=call["name"],
            args=call["args"],
            status=getattr(result, "status", "success"),
            reason=artifact.get("reason"),
            **({"answer": artifact["answer"]} if "answer" in artifact else {}),
            **({"computer": artifact["computer"]} if call["name"] == CREATE_LINUX_COMPUTER and "computer" in artifact
               else {}),
            result=text_of(result),
            screenshot=screenshot,
            message=message_to_dict(result),
        )
        return result
