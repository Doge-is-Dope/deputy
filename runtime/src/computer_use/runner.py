"""Run lifecycle for the HTTP endpoints: ownership, steering, drafts and cancellation. Drafts and inboxes exist only
while a run is active here; another server's run shows only through its desktop's run lock."""

import asyncio
import traceback
from collections.abc import Awaitable, Callable, Iterator, Sequence
from dataclasses import dataclass, field, replace

from computer_use.agent.session import Session
from computer_use.agent.inbox import Inbox, Message
from computer_use.agent.title import Titles
from computer_use.streaming import Draft, Live
from computer_use.storage import TURN, RunStore
from computer_use.users import LOCAL_USER
from computer_use.config import Approvals, RunChoices


class ConversationBusy(RuntimeError):
    """`run` is the run in progress, or None while one starts or the conversation is being deleted."""

    def __init__(self, run: str | None):
        super().__init__(f"this conversation is busy: {run or 'starting or being deleted'}")
        self.run = run


@dataclass
class Running:
    """A session in progress: its current turn, if any, and running tasks."""

    run: str | None  # its first turn's id
    task: asyncio.Task | None
    inbox: Inbox
    max_steps: int
    draft: Draft
    choices: RunChoices = RunChoices()
    user: str = LOCAL_USER
    goal: str = ""
    turn: str | None = None
    tasks: list[str] = field(default_factory=list)
    session: Session | None = None


class Runner:
    """The runs this server started that are in progress, one per conversation."""

    def __init__(self, store: RunStore, start_turn: Callable[..., Awaitable], titles: Titles):
        self.store = store
        self.start_turn = start_turn
        self.titles = titles
        self.live = Live()
        self.runs: dict[str, Running] = {}  # by conversation
        self.error: dict | None = None  # the last failed run: id, error, user
        self.following: set[asyncio.Task] = set()  # runs starting with messages an ended run didn't read
        self.closing = False  # on shutdown, unread messages are dropped

    def active_sessions(self, user: str | None = None) -> Iterator[tuple[str, str, Running]]:
        """(conversation, first run id, state) of each started session the caller may see."""
        for thread, session in self.runs.items():
            if session.run is not None and user in (None, session.user):
                yield thread, session.run, session

    def running(self, user: str | None = None) -> dict[str, str]:
        return {thread: run for thread, run, _ in self.active_sessions(user)}

    def session(self, run: str) -> Running | None:
        """The session `run` began; None if it ended or started elsewhere."""
        return next((each for each in self.runs.values() if each.run == run), None)

    def inbox(self, run: str) -> Inbox | None:
        return each.inbox if (each := self.session(run)) is not None else None

    def send(
        self, thread: str, text: str, choices: RunChoices = RunChoices(), queued: bool = False,
        computers: Sequence[str] = (),
    ) -> tuple[str, Message] | None:
        """Gives a message to the run here (or with `queued`, the next): (run id, message), None without one, or
        ConversationBusy while it starts. Models sent now apply from the next run, approvals from the next step."""
        running = self.runs.get(thread)
        if running is None:
            return None
        if running.run is None:
            raise ConversationBusy(None)
        running.choices = choices
        return running.run, running.inbox.put(text, queued, computers)

    def choose(self, run: str, approvals: Approvals) -> bool:
        """Sets how a run handles its next approval. False if it isn't running here."""
        running = self.session(run)
        if running is None:
            return False
        running.choices = replace(running.choices, approvals=approvals)
        return True

    async def delete(self, thread: str, user: str = LOCAL_USER) -> list[str]:
        """Reserves an idle conversation while its records and files are erased."""
        if thread in self.runs:
            raise ConversationBusy(self.runs[thread].run)
        self.runs[thread] = Running(None, None, Inbox(), 0, Draft())
        try:
            return await self.store.of(user).delete(thread)
        finally:
            self.runs.pop(thread, None)

    async def start(
        self,
        goal: str,
        max_steps: int,
        *,
        thread: str | None = None,
        computers: Sequence[str] = (),
        choices: RunChoices = RunChoices(),
        project: str | None = None,
        user: str = LOCAL_USER,
        sent: float | None = None,
        media: Sequence[dict] = (),
        kept: Callable[[], Awaitable[None]] | None = None,
    ) -> str:
        """Starts a run and returns its id once its log exists. `media` are the attachments' blocks; `kept` is called
        once the run has stored them. ConversationBusy while the conversation has a run in progress."""
        running = Running(None, None, Inbox(), max_steps, Draft(), choices, user, goal)
        if thread is not None:
            if thread in self.runs:
                raise ConversationBusy(self.runs[thread].run)
            # Before any await, so a simultaneous second message is refused.
            self.runs[thread] = running
        started = asyncio.get_running_loop().create_future()

        def on_event(run: str, event: dict) -> None:
            if event["type"] == "start":
                if not started.done():
                    started.set_result(run)
                turn = event["kind"] == TURN
                self.live.open(run, running.draft if turn else None)
                if turn:
                    running.turn = run
                else:
                    running.tasks.append(run)
            self.live.publish(run, event)
            if event["type"] == "end":
                self.live.close(run)
                if running.turn == run:
                    running.turn = None
                elif run in running.tasks:
                    running.tasks.remove(run)

        listeners = (on_event,)
        task = asyncio.create_task(
            self.start_turn(
                goal, max_steps=max_steps, store=self.store.of(user),
                listeners=listeners, thread=thread, computers=computers,
                inbox=running.inbox, draft=running.draft, choices=choices,
                titles=self.titles, approvals=lambda: running.choices.approvals, project=project,
                opened=lambda session: setattr(running, "session", session), sent=sent, media=media, kept=kept,
            )
        )
        try:
            await asyncio.wait([started, task], return_when=asyncio.FIRST_COMPLETED)
            if not started.done():  # it failed before it began
                started.cancel()
                task.result()
        except BaseException:
            if thread is not None:
                self.runs.pop(thread, None)
            raise
        running.run, running.task = started.result(), task
        key = thread or running.run  # a new conversation's id is its first run's id
        self.runs[key] = running
        task.add_done_callback(lambda done: self._ended(key, running, done))
        return running.run

    def _ended(self, thread: str, running: Running, task: asyncio.Task) -> None:
        for run in [running.turn, *running.tasks]:  # logs that a stop or crash left without an end
            if run is not None:
                self.live.close(run)
        if self.runs.get(thread) is running:
            del self.runs[thread]
        unread = running.inbox.close()
        if not task.cancelled() and (error := task.exception()) is not None:
            traceback.print_exception(error)
            self.error = {"run": running.run, "message": f"{type(error).__name__}: {error}", "user": running.user}
        # Messages the run didn't read become the conversation's next message once it ends or is stopped.
        if unread and not self.closing:
            follow = asyncio.get_running_loop().create_task(
                self._follow(thread, unread, running.max_steps, running.choices, running.user)
            )
            self.following.add(follow)
            follow.add_done_callback(self.following.discard)

    async def _follow(
        self, thread: str, unread: list[Message], max_steps: int, choices: RunChoices, user: str
    ) -> None:
        """Starts the next run with the first unread message; the rest go to it as steering, queued ones stay queued."""
        first, *rest = sorted(unread, key=lambda message: message.queued)  # a stable sort keeps the order sent
        try:
            await self.start(
                first.text, max_steps, thread=thread, computers=first.computers, choices=choices, user=user,
                sent=first.time,
            )
        except Exception as error:  # the run couldn't start: the messages are dropped
            traceback.print_exception(error)
            return
        for message in rest:
            self.runs[thread].inbox.put(message.text, message.queued, message.computers)

    async def stop_one(self, run: str) -> bool:
        """Stops one turn or task, leaving the rest running. False if it isn't in progress here."""
        for each in list(self.runs.values()):
            if each.session is None:
                continue
            if each.turn == run:
                return each.session.stop_turn()
            if run in each.tasks:
                return await each.session.background.stop_for_user(run)
        return False

    async def stop(self, run: str | None = None) -> None:
        """Cancels a run, or every run; each log ends as cancelled."""
        tasks = [
            each.task for each in list(self.runs.values())
            if each.task is not None and not each.task.done() and run in (None, each.run)
        ]
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.wait(tasks)

    async def close(self) -> None:
        self.closing = True
        await self.stop()
        await self.titles.close()
