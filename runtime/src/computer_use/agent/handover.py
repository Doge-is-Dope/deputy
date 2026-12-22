"""Starts a background task when the main agent hands one over."""

import asyncio
import contextlib
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Protocol

from langchain.agents.middleware import AgentMiddleware
from langchain_core.messages import ToolMessage

from computer_use.agent.background import MAX_TASKS, Background, Pick
from computer_use.agent.inbox import Inbox
from computer_use.agent.subagent import MakeAgent, Subagent
from computer_use.agent.trajectory import Trajectory
from computer_use.prompts import notes
from computer_use.storage import MAIN
from computer_use.tools.common import not_executed
from computer_use.tools.tasks import START_TASK, TaskRequest, TaskTool

ENDED, STOPPED, FAILED = "ended", "stopped", "error"


@dataclass(frozen=True)
class Handed:
    """A task's remembered rules: the full text for its agent, and each rule's id and text for its log."""

    text: str = ""
    rules: Sequence[dict[str, str]] = ()


class SessionMemory(Protocol):
    async def recall(self) -> bool: ...  # once per session; whether there are rules to pass on
    def middleware(self, run: str) -> list[AgentMiddleware]: ...  # for the main agent's calls in this turn
    async def hand(self, ids: list[str]) -> Handed: ...  # each rule counted as used


def task_tool(
    kind: type[Subagent], make: MakeAgent, background: Background, user: Inbox, turn: Callable[[], Trajectory],
    session: str, thread: str, memory: SessionMemory | None = None, pick: Pick | None = None,
) -> TaskTool:
    """`kind`'s part of start_task. A task holds its resource (found by `pick`) under its log's run id until it ends,
    so only one task at a time runs on it."""

    async def start(request: TaskRequest) -> str | ToolMessage:
        # One start at a time: a refusal is decided before the log exists, from the state the previous start left.
        async with background.starting:
            return await begin(request)

    async def begin(request: TaskRequest) -> str | ToolMessage:
        call = {"id": request.call_id, "name": START_TASK}
        resource = None
        if pick is not None:
            picked = await pick(request.computer)
            if isinstance(picked, tuple):  # a refusal
                return not_executed(call, *picked)
            resource = picked
        if resource is not None and (using := background.holding(resource)) is not None:
            return not_executed(call, *resource.in_use(using.id, using.started))
        if background.full:
            return not_executed(call, notes.full(MAX_TASKS), "tooManyTasks")
        parent = turn()
        if resource is not None and (refused := await resource.acquire(parent.run)) is not None:
            return not_executed(call, *refused)
        # A failure before the task runs releases the resource and ends the log here; afterwards the task does both.
        log = None
        try:
            log = await Trajectory.open(parent.store, parent.listeners)
            handed = await memory.hand(list(request.rules)) if memory is not None and request.rules else Handed()
            log.start_task(thread, session, parent.run, background.number(), kind.agent, request.task, request.title,
                           resource.id if resource is not None else None)
            if resource is not None:
                resource.taken_by(log.run)
            worker = make(log, handed.text, resource, request.files)
        except BaseException as error:
            if log is not None:
                log.end(FAILED, "", error if isinstance(error, Exception) else None)
                with contextlib.suppress(Exception):
                    await log.store.flush(log.run)
            if resource is not None:
                resource.release()
            raise

        async def work(id: str, told: Inbox):
            worker.task_id = id
            if handed.rules:
                log.note(notes.following(len(handed.rules)), "memoryUsed", rules=list(handed.rules))
            ending, reply, by = FAILED, "", None
            try:
                result = await worker.run(request.task, told)
                ending, reply = ENDED, result[1].get("reply", "")
                return result
            except asyncio.CancelledError as stop:
                ending, by = STOPPED, next(iter(stop.args), None)
                raise
            finally:
                log.end(ending, reply, by=by, agent_stop_reason=worker.stop_reason)
                if resource is not None:  # release before the flush, which a second stop may cut short
                    resource.release()
                with contextlib.suppress(Exception):  # keep the stop or error; the store logs flush errors
                    await log.store.flush(log.run)

        return notes.started(background.start(
            kind.agent, request.task, work, worker.steps, turn=parent, record=log.run, heard=len(user.read(MAIN)),
            title=request.title, plan_steps=list(request.steps), resource=resource,
        ), resource.name() if resource is not None else None)

    return TaskTool(kind.agent, kind.about, start)
