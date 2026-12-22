"""Per-desktop files shared by every process (desktops.py): who has control (agent and live-view input obey it), the
run lock allowing one task across processes (such as the eval's, eval/README.md), and the one step awaiting the
user's approval. Only the user returns control to the agent."""

import asyncio
import contextlib
import fcntl
import json
import logging
import os
import time
from collections.abc import AsyncIterator
from contextlib import AbstractAsyncContextManager
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Literal, Protocol, TextIO

from computer_use.computers import Computer, ComputerError
from computer_use.files.local import atomic_write

Owner = Literal["agent", "user"]
Decision = Literal["approve", "reject"]
POLL_SECONDS = 1.0
# An approved step goes out within this time.
APPROVAL_POLL_SECONDS = 0.25
# An action holds the control lock for a second or so, a held key up to 10 s.
LOCK_POLL_SECONDS = 0.01

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ControlState:
    owner: Owner
    since: float
    reason: str = ""

    def allows_input(self, owner: Owner) -> bool:
        return self.owner == owner


class Control(Protocol):
    def read(self) -> ControlState: ...
    def write(self, owner: Owner, reason: str = "") -> ControlState: ...
    def locked(self) -> AbstractAsyncContextManager[ControlState]: ...
    async def wait_for_agent(self) -> float | None: ...


class ControlSyncError(ComputerError):
    """The desktop cannot be observed, so control is not returned to the agent."""


class ControlFile:
    """Who has the desktop, in a file every server sharing it reads."""

    def __init__(self, path: Path):
        self.path = path

    def read(self) -> ControlState:
        try:
            return ControlState(**json.loads(self.path.read_text()))
        except FileNotFoundError:  # never switched: the agent has had it from the start
            return ControlState("agent", 0.0)

    def write(self, owner: Owner, reason: str = "") -> ControlState:
        state = ControlState(owner, time.time(), reason)
        atomic_write(self.path, json.dumps({"owner": owner, "since": state.since, "reason": reason}).encode())
        return state

    @contextlib.asynccontextmanager
    async def locked(self) -> AsyncIterator[ControlState]:
        """Who has control, fixed everywhere until the block ends; actions go inside it, so handovers wait for them."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.with_suffix(".lock").open("a") as file:  # closing it lets go of the lock
            while True:
                try:
                    fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:  # poll, so the event loop runs and a stop gets through
                    await asyncio.sleep(LOCK_POLL_SECONDS)
            yield self.read()

    async def wait_for_agent(self) -> float | None:
        """Waits until the agent has the desktop. Returns how long ago the user took it, or None if it never left."""
        state = self.read()
        if state.allows_input("agent"):
            return None
        while not self.read().allows_input("agent"):
            await asyncio.sleep(POLL_SECONDS)
        return time.time() - state.since


@dataclass(frozen=True)
class Approval:
    """A step awaiting approval, and the answer; `id` is the tool call's, so an answer approves only that call."""

    id: str
    run: str
    tool: str
    consequence: str  # what the step will do, in the agent's words
    screenshot: str | None  # media file: the screen the step was decided from, target marked
    since: float
    decision: Decision | None = None
    note: str = ""
    by: str = ""  # "web" or "cli"


class ApprovalFile:
    """The desktop's step awaiting approval, in a file every server reads. One at most: one task, one call at a time."""

    def __init__(self, path: Path):
        self.path = path

    def read(self) -> Approval | None:
        try:
            return Approval(**json.loads(self.path.read_text()))
        except (FileNotFoundError, ValueError, TypeError):
            return None

    def ask(self, approval: Approval) -> None:
        atomic_write(self.path, json.dumps(asdict(approval)).encode())

    def pending(self, run: str | None) -> Approval | None:
        """The step awaiting an answer, if `run` (the desktop's run) asked it. A crashed run's file gets no answer."""
        approval = self.read()
        if approval is None or approval.decision is not None or approval.run != run:
            return None
        return approval

    def decide(self, id: str, decision: Decision, note: str = "", by: str = "") -> bool:
        """Answers step `id`, once. False if it isn't awaiting an answer."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.with_suffix(".lock").open("a") as file:  # the page and the CLI may answer at once
            fcntl.flock(file, fcntl.LOCK_EX)
            approval = self.read()
            if approval is None or approval.id != id or approval.decision is not None:
                return False
            self.ask(replace(approval, decision=decision, note=note, by=by))
            return True

    def clear(self, id: str) -> None:
        approval = self.read()
        if approval is not None and approval.id == id:
            self.path.unlink(missing_ok=True)

    async def wait(self, id: str, control: Control) -> Approval | None:
        """Blocks until the user answers step `id`, or None if they take the desktop instead. Only an answer approves:
        with no answer it waits forever, and a missing request reads as a rejection."""
        while True:
            if control.read().owner == "user":
                return None
            approval = self.read()
            if approval is None or approval.id != id:
                return Approval(id, "", "", "", None, time.time(), "reject")
            if approval.decision is not None:
                return approval
            await asyncio.sleep(APPROVAL_POLL_SECONDS)


async def hand_over(control: Control, computer: Computer, owner: Owner, reason: str) -> ControlState:
    """Hands the desktop to `owner` after the action in flight, then releases all keys and buttons held."""
    async with control.locked() as current:
        if owner == "user" and current.owner == "user":
            return current
        if owner == "agent":
            try:
                status = await computer.status()
                if status.connected:
                    await computer.screenshot()
            except ComputerError as error:
                raise ControlSyncError("Observe the desktop successfully before returning desktop control.") from error
            if not status.connected:
                raise ControlSyncError("Reconnect the desktop before returning desktop control.")
        control.write(owner, reason)
        await let_go(computer)
    return control.read()


async def release_input(control: Control, computer: Computer, owner: Owner) -> None:
    """Releases all keys and buttons still down if `owner` has the desktop: after a run, or the live view, ends."""
    async with control.locked() as state:
        if state.owner == owner:
            await let_go(computer)


async def let_go(computer: Computer) -> None:
    try:
        await computer.release_all()
    except ComputerError as error:  # e.g. the display is gone, so nothing is held; control changes anyway
        logger.warning("could not let go of held keys and buttons: %s", error)


class DesktopBusy(RuntimeError):
    """Another run has the desktop. `run` is None while it starts; `since` is when it took it, if known."""

    def __init__(self, run: str | None, since: float | None = None):
        super().__init__(f"another run has the desktop: {run or 'one that is starting'}")
        self.run = run
        self.since = since


class RunLock:
    """Cross-process lock held while a run uses the desktop; the kernel releases it on exit, crashes included. The file
    names the run and pid so others can show who has it and spot a crashed holder's file."""

    def __init__(self, path: Path):
        self.path = path
        self._file: TextIO | None = None
        self._since = 0.0

    @property
    def held(self) -> bool:
        return self._file is not None

    def acquire(self, run: str | None = None) -> None:
        """Takes the desktop for `run`, or raises DesktopBusy. A run without a log yet is named later with `name`."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        file = open(os.open(self.path, os.O_RDWR | os.O_CREAT, 0o644), "r+", encoding="utf-8")
        try:
            fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            file.close()
            holder = self.holder()
            raise DesktopBusy(*(holder.get("run"), holder.get("since")) if holder else (None,)) from None
        self._file = file
        self._since = time.time()
        self._write({"run": run, "pid": os.getpid(), "since": self._since} if run else
                    {"pid": os.getpid(), "since": self._since})

    def release(self) -> None:
        self._file.truncate(0)
        self._file.close()  # releases the lock
        self._file = None

    def __enter__(self) -> "RunLock":
        self.acquire()
        return self

    def __exit__(self, *error) -> None:
        self.release()

    def name(self, run: str) -> None:
        self._write({"run": run, "pid": os.getpid(), "since": self._since})

    def _write(self, holder: dict) -> None:
        self._file.seek(0)
        self._file.truncate()
        self._file.write(json.dumps(holder))
        self._file.flush()

    def holder(self) -> dict | None:
        """{"run", "pid", "since"} of the holder ("run" missing while it starts), or None. Read without the lock so a
        starting run never finds it busy; writes empty the file first, so an empty read is retried once."""
        for _ in range(2):
            try:
                text = self.path.read_text(encoding="utf-8")
            except FileNotFoundError:
                return None
            if text:
                break
        try:
            holder = json.loads(text or "null")
        except ValueError:
            return None
        return holder if isinstance(holder, dict) and _running(holder.get("pid")) else None


def _running(pid) -> bool:
    """Whether a process still runs; a crashed run's file still names its pid."""
    if not isinstance(pid, int):
        return False
    try:
        os.kill(pid, 0)
    except PermissionError:  # another user's process
        return True
    except (OSError, OverflowError):
        return False
    return True
