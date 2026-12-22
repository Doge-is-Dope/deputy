"""The host's lease, held only while the agent has the desktop. It expires within seconds unless renewed, and the host
then stops what runs, so a dead runtime or a takeover leaves nothing running on Windows."""

import asyncio
import contextlib
import time

from computer_use.computers import Status
from computer_use.desktop.control import Control
from computer_use.native import Channel, HostError

# The lease lasts 5 to 10 s; this survives two lost renewals.
BEAT_SECONDS = 1.5
BEAT_TIMEOUT_SECONDS = 3.0
# Outside a task, how long a check that the host answers is reused.
STATUS_SECONDS = 30.0


class Lease:
    def __init__(self, channel: Channel, control: Control):
        self.channel = channel
        self.control = control
        self.target: dict | None = None  # the session and lease commands are for; None while not held
        self.capabilities: list[str] = []  # what the host can do, as it last described itself
        self.problem = "not started yet"  # why not held, for the agent
        self._task: asyncio.Task | None = None
        self._checked: tuple[float, Status] | None = None
        self._check: asyncio.Future[Status] | None = None  # the describe call in progress, shared

    async def status(self) -> Status:
        """Whether the host answers: yes while the lease is held, else the last describe call's result."""
        if self.target is not None:
            return Status(True)
        if self._checked is not None and time.monotonic() - self._checked[0] < STATUS_SECONDS:
            return self._checked[1]
        if self._check is None or self._check.done():
            self._check = asyncio.ensure_future(self._describe())
        return await asyncio.shield(self._check)

    async def _describe(self) -> Status:
        try:
            await self.channel.call("describe", timeout=BEAT_TIMEOUT_SECONDS)
            status = Status(True)
        except HostError as error:
            status = Status(False, str(error))
        self._checked = (time.monotonic(), status)
        return status

    async def start(self) -> None:
        await self.step()
        self._task = asyncio.create_task(self._run())

    async def close(self) -> None:
        if self._task:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
        self._task = None
        await self._give_up("the desktop task ended")

    async def _run(self) -> None:
        while True:
            await asyncio.sleep(BEAT_SECONDS)
            await self.step()

    async def step(self) -> None:
        """Holds the lease exactly while the agent has the desktop. A failed call changes no control, and the lease is
        taken again once the host answers."""
        if not self.control.read().allows_input("agent"):
            await self._give_up("the user has control of the desktop")
            return
        try:
            if self.target is None:
                described = await self.channel.call("describe", timeout=BEAT_TIMEOUT_SECONDS)
                self.capabilities = list(described.get("capabilities") or [])
                resumed = await self.channel.call("control.resume", described["target"], timeout=BEAT_TIMEOUT_SECONDS)
                self.target, self.problem = resumed["target"], ""
            else:
                await self.channel.call("control.heartbeat", self.target, timeout=BEAT_TIMEOUT_SECONDS)
        except (HostError, KeyError) as error:
            self.target = None
            self.problem = str(error) or type(error).__name__

    async def _give_up(self, why: str) -> None:
        target, self.target, self.problem = self.target, None, why
        if target is not None:
            with contextlib.suppress(HostError):  # if the host is unreachable, the lease expires on its own
                await self.channel.call("control.takeover", target, timeout=BEAT_TIMEOUT_SECONDS)
