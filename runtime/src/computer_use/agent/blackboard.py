"""The conversation as task agents see it: the plan, the running tasks, and what has been done so far."""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from typing import Protocol

from computer_use.agent.history import Log, tasks, user_messages
from computer_use.agent.plan import Plan
from computer_use.agent.trajectory import Trajectory
from computer_use.events import PlanStep
from computer_use.prompts import notes
from computer_use.storage import TURN, Event, RunSummary, Runs


class Tasks(Protocol):
    def on_steps(self) -> dict[str, list[str]]: ...  # task ids, grouped by assigned plan step
    def at_work(self) -> list[dict]: ...  # each one's id, agent, title and steps
    async def ask(self, id: str, question: str) -> str: ...


@dataclass(frozen=True)
class Board:
    """What one task sees: user messages from other sessions, every ended task, the plan and the running tasks."""

    reader: str
    requests: list[str]
    tasks: list[dict]
    plan: Sequence[PlanStep] = ()
    running: Sequence[dict] = ()

    @property
    def text(self) -> str:
        parts = (notes.plan_on_board(self.plan, self.reader), notes.others_at_work(self.running, self.reader),
                 notes.blackboard(self.requests, self.tasks))
        return "\n\n".join(part for part in parts if part)


@dataclass
class Blackboard:
    store: Runs
    thread: str
    session: str
    plan: Plan
    tasks: Tasks
    finished: dict[str, tuple[list[str], list[dict]]] = field(default_factory=dict)  # ended turns' parts, by run id

    async def read(self, reader: str) -> Board:
        requests, ended = [], []
        for summary in await self.store.runs(self.thread):
            if summary.kind == TURN:
                said, done = self.finished.get(summary.id) or await self.turn(summary)
                requests += said
                ended += done
        return Board(reader, requests, ended, self.plan.view(self.tasks.on_steps()), self.tasks.at_work())

    async def turn(self, summary: RunSummary) -> tuple[list[str], list[dict]]:
        read = self.parts(await self.store.events(summary.id))
        if summary.ended is not None:
            self.finished[summary.id] = read
        return read

    def add_turns(self, logs: Iterable[Log]) -> None:
        """Cache ended turns from logs already read, so the board doesn't read them again."""
        for log in logs:
            if log.summary.kind == TURN and log.summary.ended is not None:
                self.finished[log.summary.id] = self.parts(log.events)

    def parts(self, events: list[Event]) -> tuple[list[str], list[dict]]:
        """A turn's part of the board: its user messages if another session ran it, and the tasks that ended in it."""
        other_session = bool(events) and events[0]["type"] == "start" and events[0]["session"] != self.session
        return user_messages(events) if other_session else [], tasks(events)

    def show(self, log: Trajectory) -> None:
        """Log the current plan for the page, if there is one."""
        if self.plan.steps:
            log.plan(self.plan.snapshot(self.tasks.on_steps()))
