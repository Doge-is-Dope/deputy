"""Background tasks (up to MAX_TASKS per session, each with its own log) and the reports that wake the main agent
when one ends or fails."""

import asyncio
import time
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from typing import Protocol

from langchain_core.messages import HumanMessage

from computer_use.agent.failures import error_code
from computer_use.agent.inbox import Inbox
from computer_use.agent.subagent import Result
from computer_use.agent.trajectory import Trajectory
from computer_use.events import ActionReason
from computer_use.prompts import notes

MAX_TASKS = 6
FAILURE_CHARS = 1000
# Recorded at the end of a task's log when the user stopped it.
USER = "user"


# Why a task can't start: a message for the main agent and a reason code for the page.
Refusal = tuple[str, ActionReason]


class Resource(Protocol):
    """What only one task at a time may hold, from `acquire` until `release`."""

    id: str  # recorded in its task's log

    def in_use(self, task: str, since: float) -> Refusal: ...  # while this session's `task` holds it
    async def acquire(self, run: str) -> Refusal | None: ...  # on refusal, holds nothing
    def taken_by(self, run: str) -> None: ...  # the run whose log holds it from now on
    def name(self) -> str: ...  # told to the main agent when the task starts
    def release(self) -> None: ...  # a no-op if not held


# Finds the resource for the target a hand-over names (None if none), or returns why the task can't have one.
Pick = Callable[[str | None], Awaitable["Resource | Refusal"]]


@dataclass
class Job:
    id: str
    record: str  # the run id of its log
    agent: str
    brief: str
    started: float
    inbox: Inbox
    steps: Callable[[], Awaitable[list[str]]]  # one line per step so far, read from the log
    task: asyncio.Task
    title: str = ""
    heard: int = 0  # how many of the user's messages it has seen, through its brief or tell_task
    missed: list[str] = field(default_factory=list)  # messages that arrived after it stopped reading
    plan_steps: Sequence[str] = ()
    plan_note: str = ""  # the plan's state when it ended, sent after its result
    answered: asyncio.Event = field(default_factory=asyncio.Event)
    answer: str = ""  # the main agent's last message to it, without the runtime's additions
    resource: Resource | None = None  # such as a desktop


COMPUTERS = "computers"  # event name of the runtime's list of the user's computers
COMPACTED = "compacted"  # event name of the note carrying the summary of the turns before it
REFUSED = "request_refused"  # event name of the note that the model service refused the turn's request


def runtime_message(text: str, event: str, content: list[dict] | None = None, **fields) -> HumanMessage:
    """A runtime message to the main agent. Model APIs only take it as a user message, so its text and
    `additional_kwargs` (which they don't send) mark it as the runtime's."""
    blocks = [{"type": "text", "text": f"{notes.FROM_RUNTIME} {text}"}, *(content or [])]
    return HumanMessage(content=blocks, additional_kwargs={"runtime": {"event": event, **fields}})


def missed(job: Job) -> list[dict]:
    if not job.missed:
        return []
    return [{"type": "text", "text": notes.missed(job.missed)}]


def report(job: Job, outcome: Result | BaseException) -> HumanMessage:
    if isinstance(outcome, BaseException):
        error = f"{type(outcome).__name__}: {outcome}"[:FAILURE_CHARS]
        if error_code(outcome).startswith("E-MODEL"):
            error = f"the model service reported an error. {error}"
        return runtime_message(notes.task_failed(job.id, job.agent, job.brief, error), "task_failed", missed(job),
                               id=job.id, agent=job.agent, brief=job.brief)
    content, artifact = outcome
    plan = [{"type": "text", "text": job.plan_note}] if job.plan_note else []
    return runtime_message(notes.task_ended(job.id, job.agent, job.brief), "task_ended", content + plan + missed(job),
                           id=job.id, agent=job.agent, brief=job.brief, artifact=artifact)


def from_user(message) -> bool:
    return isinstance(message, HumanMessage) and "runtime" not in message.additional_kwargs


class Background:
    """A session's background tasks, plus ended ones the main agent hasn't heard about yet."""

    def __init__(self, on_task: Callable[["Job", Result | BaseException | None], None] = lambda *_: None):
        self.on_task = on_task  # called at each start, and at each end with the outcome (None if cancelled)
        self.jobs: dict[str, Job] = {}
        self.started = 0
        self.ended: list[tuple[Job, Result | BaseException]] = []
        self.asked: list[tuple[Job, str]] = []  # questions the main agent hasn't seen yet
        self.starting = asyncio.Lock()
        self.told: list[HumanMessage] = []  # for the main agent's next call; they don't wake it
        self._changed = asyncio.Event()

    @property
    def running(self) -> bool:
        return bool(self.jobs)

    @property
    def full(self) -> bool:
        return len(self.jobs) >= MAX_TASKS

    def holding(self, resource: Resource) -> Job | None:
        return next((job for job in self.jobs.values() if job.resource is resource), None)

    def on_steps(self) -> dict[str, list[str]]:
        """Running task ids, grouped by the plan step assigned to them."""
        running: dict[str, list[str]] = {}
        for job in self.jobs.values():
            for step in job.plan_steps:
                running.setdefault(step, []).append(job.id)
        return running

    def at_work(self) -> list[dict]:
        return [{"id": job.id, "agent": job.agent, "title": job.title, "steps": list(job.plan_steps)}
                for job in self.jobs.values()]

    @property
    def news(self) -> bool:
        return bool(self.ended or self.asked)

    def number(self) -> str:
        return f"t{self.started + 1}"

    def start(self, agent: str, brief: str, work: Callable[[str, Inbox], Awaitable[Result]],
              steps: Callable[[], Awaitable[list[str]]], *, turn: Trajectory, record: str, heard: int = 0,
              title: str = "", plan_steps: Sequence[str] = (), resource: Resource | None = None) -> str:
        id, inbox = self.number(), Inbox()
        self.started += 1
        job = Job(id, record, agent, brief, time.time(), inbox, steps, asyncio.create_task(work(id, inbox)), title,
                  heard, plan_steps=plan_steps, resource=resource)
        self.jobs[id] = job
        turn.task(id, agent, brief, title, record)
        job.task.add_done_callback(lambda _: self._end(job))
        self.on_task(job, None)
        return id

    def _end(self, job: Job) -> None:
        self.jobs.pop(job.id, None)
        self.asked = [each for each in self.asked if each[0] is not job]
        # The task reads its messages before it ends (middleware.subagent), but one can still arrive later.
        job.missed = [message.text for message in job.inbox.pending()]
        job.inbox.close()
        outcome = None
        if not job.task.cancelled():  # a cancel came from stop_task (the main agent knows) or the whole run
            outcome = job.task.exception() or job.task.result()
            self.ended.append((job, outcome))
        self._changed.set()  # before on_task, which logs: the main agent must hear of the end even if logging fails
        self.on_task(job, outcome)

    async def stop_for_user(self, record: str) -> bool:
        """Stop the task logging to `record` for the user and tell the main agent at its next call. False if none."""
        job = next((each for each in self.jobs.values() if each.record == record), None)
        if job is None:
            return False
        await self.stop(job.id, USER)
        self.told.append(runtime_message(notes.stopped_by_user(job.id, job.agent, job.brief), "task_stopped",
                                         id=job.id, agent=job.agent, record=job.record))
        return True

    def tell(self, id: str, text: str) -> None:
        self.jobs[id].inbox.put(text)
        self.jobs[id].answered.set()

    def notify(self, text: str) -> None:
        """Unlike `tell`, it doesn't answer a task's question."""
        for job in self.jobs.values():
            job.inbox.put(text)

    async def ask(self, id: str, question: str) -> str:
        """Wake the main agent with a task's question and wait for its reply, with no time limit: it may need to ask
        the user."""
        job = self.jobs[id]
        job.answered.clear()
        self.asked.append((job, question))
        self._changed.set()
        await job.answered.wait()
        return job.answer

    async def stop(self, id: str | None = None, by: str | None = None) -> None:
        """Stop one task or all, and wait until they release what they held. `by` is logged last."""
        jobs = [self.jobs[id]] if id is not None else list(self.jobs.values())
        for job in jobs:
            job.task.cancel(by)
        await asyncio.gather(*(job.task for job in jobs), return_exceptions=True)

    async def wait(self) -> None:
        while not self.news and self.jobs:
            self._changed.clear()
            await self._changed.wait()

    def reports(self) -> list[HumanMessage]:
        """Pending messages for the main agent, each returned once: queued ones, then questions, then ends."""
        asked = [runtime_message(notes.task_asks(job.id, job.agent, question), "task_asked", id=job.id, agent=job.agent)
                 for job, question in self.asked]
        messages = [*self.told, *asked, *[report(job, outcome) for job, outcome in self.ended]]
        self.asked.clear()
        self.ended.clear()
        self.told.clear()
        return messages

    async def status(self) -> HumanMessage | None:
        """Running tasks' progress, read from their logs, so the main agent answers from facts."""
        jobs = list(self.jobs.values())  # a task may end while its log is read
        if not jobs:
            return None
        parts = [
            notes.task_running(job.id, job.agent, time.time() - job.started, job.brief, await job.steps())
            for job in jobs
        ]
        return runtime_message("\n\n".join(parts), "task_status", ids=[job.id for job in jobs])
