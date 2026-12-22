"""The users' saved desktops, connected on demand and shared by every process. A desktop's id is unique only within
its user's, so sessions, state and locks are kept by (user, id). Only the run lock's holder connects or disconnects
one, so no desktop is pulled out from under a task. Agents never read a desktop's kind: a new one needs its rules in
storage.desktops (KINDS, checked, record), desktop.routes' save and create_local (its defaults), a Computer in
adapters.build_computer, and here where its files pass (Desktop.exchange), how its session comes up (connect) and goes
(disconnect, delete), which of its sessions are live (_find), when it can't connect (refusal) and whether one that went
down starts again (needs_start).

A remote computer's session is an rdp-session process holding its folder's lock. A local one is a desktop the launcher
runs, with no process here (local_desktops): it lasts until it is shut down, and a runtime that restarted finds it
again as it connects it."""

import asyncio
import contextlib
import fcntl
import logging
import os
import shutil
import signal
import subprocess
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from secrets import token_hex

from computer_use import session_folder
from computer_use.computers import (
    LAUNCHER_OFF, NO_PASSWORD, OS, START_FAILED, USER_LIMIT, Computer, ComputerError, Status,
)
from computer_use.local_desktops import LauncherError, LocalDesktops
from computer_use.desktop.control import ApprovalFile, Control, ControlFile, RunLock
from computer_use.desktop.executor import RECONNECT_SIGN_IN_SECONDS
from computer_use.dropoff import Exchange, NoExchange
from computer_use.native.files import WindowsExchange
from computer_use.native.lease import Lease
from computer_use.prompts import notes
from computer_use.storage.desktops import (
    KINDS, DesktopSpec, DesktopStore, Secrets, desktop_key as _key, fun_name, save_numbered,
)

logger = logging.getLogger(__name__)
# An RDP sign-in usually takes under 15 s.
CONNECT_SECONDS = 60
CONNECT_POLL_SECONDS = 0.25
# A sessions-folder scan is reused this long; the live view asks many times a second.
LOOK_SECONDS = 1.0
STOP_SECONDS = 5
MAX_LOCAL = 2  # local computers per user
CONTROL_FILE = "control.json"
APPROVAL_FILE = "approval.json"
# What a refusal tells the agent and the raw error, by reason (Desktops.refusal and create_local).
REFUSALS = {
    LAUNCHER_OFF: "this runtime starts no local computers now",
    USER_LIMIT: f"each user has at most {MAX_LOCAL} local computers",
}


@dataclass(frozen=True)
class Desktop:
    user: str  # who saved and connected it
    spec: DesktopSpec
    computer: Computer
    tools: Lease | None  # its Windows Tools host, if any
    shared: Exchange | None  # a local desktop's shared folder
    folder: Path  # removed on disconnect
    state: Path  # kept across sessions: control, the pending approval, the run lock

    @property
    def os(self) -> OS:
        return self.spec.os

    @property
    def control(self) -> ControlFile:
        return ControlFile(self.state / CONTROL_FILE)

    @property
    def approvals(self) -> ApprovalFile:
        return ApprovalFile(self.state / APPROVAL_FILE)

    def exchange(self, commands: bool) -> Exchange:
        """Where files pass between it and the conversation in a task that may run commands or not: a local desktop's
        shared folder, or a Windows computer's host, under the lease a task holds only with commands."""
        if self.shared is not None:
            return self.shared
        if self.tools is not None:
            return WindowsExchange(self.tools) if commands else NoExchange(notes.FILES_NEED_COMMANDS)
        return NoExchange(notes.NO_FILE_HOST)


BuildComputer = Callable[[DesktopSpec, Path], Computer]  # from a spec and its session's folder
BuildTools = Callable[[Secrets, Control], Lease | None]  # its Windows Tools host, from its secrets


def _alive(lock: Path) -> bool:
    """Whether the process holding `lock` still runs; the kernel releases it when the holder exits."""
    try:
        with lock.open("rb") as file:  # shared, so probes from other processes don't block each other
            fcntl.flock(file, fcntl.LOCK_SH | fcntl.LOCK_NB)
    except BlockingIOError:
        return True
    except FileNotFoundError:
        return False
    return False


async def wait_connected(desktop: Desktop, seconds: float = CONNECT_SECONDS) -> Status:
    """Waits for the session to come up and draw, or returns why waiting won't help (sign-in refused, unreachable)."""
    deadline = time.monotonic() + seconds
    waited = False
    while not (status := await desktop.computer.status()).connected:
        if status.final or time.monotonic() >= deadline:
            return status
        waited = True
        await asyncio.sleep(CONNECT_POLL_SECONDS)
    if waited:  # the window appears before the desktop is drawn in it
        await asyncio.sleep(RECONNECT_SIGN_IN_SECONDS)
    return status


class Desktops:
    """The users' saved desktops (`store`) and the connected ones, by (user, id)."""

    def __init__(self, folder: Path, state: Path, store: DesktopStore, build_computer: BuildComputer,
                 build_tools: BuildTools, rdp_session: Sequence[str] = ("rdp-session",),
                 local: LocalDesktops | None = None):
        self.folder = folder  # <user>/<id>/ per live session
        self.state = state  # <user>/<id>/ per desktop, kept until the user deletes it
        self.store = store
        self.build_computer = build_computer
        self.build_tools = build_tools
        self.rdp_session = tuple(rdp_session)  # the command that runs one RDP session
        self.local = local  # None: no local computers
        self._creating: dict[str, asyncio.Lock] = {}
        # By (user, id): the session it was built for, and the desktop. A reconnect (a new stamp) may change the
        # display, so it gets a new Computer.
        self._desktops: dict[tuple[str, str], tuple[session_folder.Session, Desktop]] = {}
        self._looked = 0.0
        self._looking = asyncio.Lock()  # one scan at a time; waiters get its result
        # Polled so ended RDP sessions' processes don't stay zombies. Not asyncio subprocesses: asyncio ends its
        # children when it closes, and a session must outlive the process that started it.
        self._rdp_sessions: list[subprocess.Popen] = []

    def lock(self, user: str, id: str) -> RunLock:
        """The run lock of `user`'s desktop `id`, connected or not."""
        return RunLock(self._state(user, id) / "run.lock")

    def _state(self, user: str, id: str) -> Path:
        return self.state.joinpath(*_key(user, id))

    def _control(self, user: str, id: str) -> ControlFile:
        return ControlFile(self._state(user, id) / CONTROL_FILE)

    # --- which desktops are connected ---

    async def connected(self) -> list[Desktop]:
        """Connected desktops of every user, in (user, id) order, whichever process connected them; ones still starting
        are left out."""
        if time.monotonic() - self._looked >= LOOK_SECONDS:
            async with self._looking:
                if time.monotonic() - self._looked >= LOOK_SECONDS:
                    await self._look()
        return [desktop for _, desktop in self._desktops.values()]

    async def connected_of(self, user: str) -> list[Desktop]:
        """The connected desktops of `user`."""
        return [desktop for desktop in await self.connected() if desktop.user == user]

    async def _refresh(self) -> None:
        """Scans again now, since a scan in progress may predate this process's own connect or disconnect."""
        async with self._looking:
            await self._look()

    async def get(self, user: str, id: str) -> Desktop | None:
        return next((desktop for desktop in await self.connected_of(user) if desktop.spec.id == id), None)

    async def _look(self) -> None:
        """Drops desktops whose session ended or was replaced, and builds one for each new session."""
        found = {(user, session.spec.id): session for session, user in self._find()}
        for key, (session, _) in list(self._desktops.items()):
            if key not in found or found[key] != session:
                await self._drop(key)
        for (user, id), session in found.items():
            if (user, id) not in self._desktops:
                spec = session.spec
                tools = await self._tools(user, spec, self._control(user, id))
                computer = self.build_computer(spec, session.folder)
                shared = self.local.exchange(user, id) if spec.kind == "local" else None
                self._desktops[user, id] = (session, Desktop(user, spec, computer, tools, shared, session.folder,
                                                             self._state(user, id)))
        self._desktops = dict(sorted(self._desktops.items()))
        self._looked = time.monotonic()

    def _find(self):
        """Each live session: (session, who connected it). Its folder <user>/<id>/ names whose it is."""
        for folder in sorted(self.folder.glob("*/*/")) if self.folder.exists() else ():
            user = folder.parent.name
            try:
                _key(user, folder.name)
            except ValueError:  # not named for a user's computer
                continue
            if (found := session_folder.read(folder)) is None:
                continue
            spec = found.spec
            # rdp-session.sh holds the lock while its session lives; a local desktop's has none.
            if (folder / "session.lock").exists() and not _alive(folder / "session.lock"):
                continue
            if spec.id != folder.name or spec.kind not in KINDS:
                continue
            # A local desktop's display must still lead to its own socket.
            if spec.kind == "local" and not (self.local and self.local.live(user, spec.id, found.display)):
                continue
            yield found, user

    async def _tools(self, user: str, spec: DesktopSpec, control: Control) -> Lease | None:
        """The Windows Tools host; None if there is none or its URL can't be read (the desktop works without it)."""
        if not spec.has_tools:
            return None
        try:
            return self.build_tools(await self.store.secrets(user, spec.id), control)
        except Exception as error:  # e.g. the secret key changed, or the store is down
            logger.warning("%s: its Windows Tools URL cannot be used (%s)", spec.name, type(error).__name__)
            return None

    async def _drop(self, key: tuple[str, str]) -> None:
        _, desktop = self._desktops.pop(key, (None, None))
        if desktop is not None:
            with contextlib.suppress(Exception):
                await desktop.computer.close()

    # --- connecting ---

    def refusal(self, spec: DesktopSpec) -> str:
        """Why `spec` can't connect here now, as a reason code (computers); "" if it may. What changes from moment to
        moment (the host's room, the computer's answer) is reported by connect."""
        if spec.kind == "local" and not self.local_on():
            return LAUNCHER_OFF
        return ""

    async def needs_start(self, desktop: Desktop) -> bool:
        """Whether a connected desktop that is down starts again when a task needs it: a local one that ended does; a
        remote one reports why it is down instead."""
        return desktop.spec.kind == "local" and not (await desktop.computer.status()).connected

    def local_on(self) -> bool:
        """Whether this runtime starts local computers now: it has a launcher, and the launcher's socket."""
        return self.local is not None and self.local.reachable()

    async def usable(self, user: str) -> list[DesktopSpec]:
        """The user's saved desktops that may connect here, for agents to choose from."""
        return [each for each in await self.store.list(user) if not self.refusal(each)]

    async def create_local(self, user: str, spec: DesktopSpec | None = None, secrets: Secrets = Secrets()) -> DesktopSpec:
        """Saves a new local computer for `user`, not started: `spec` (a fresh id by default) under its name, or unnamed
        under a fun_name the user has not used, numbered if taken meanwhile. ComputerError (launcher_off, user_limit)
        if it can't be; ValueError for a malformed spec. Whether the host has room is told when it starts. One at a
        time per user, so two at once can't pass the limit."""
        spec = spec or DesktopSpec(token_hex(6), "", "local", os="linux")
        async with self._creating.setdefault(user, asyncio.Lock()):
            saved = await self.store.list(user)
            if not self.local_on():
                raise ComputerError(f"no new local computer: {REFUSALS[LAUNCHER_OFF]}", LAUNCHER_OFF)
            if sum(each.kind == "local" for each in saved) >= MAX_LOCAL:
                raise ComputerError(f"no new local computer: {REFUSALS[USER_LIMIT]}", USER_LIMIT)
            if not spec.name.strip():
                spec = replace(spec, name=fun_name({each.name for each in saved}))
            return await save_numbered(self.store, user, spec, secrets)  # which refuses any secret

    async def connect(self, user: str, id: str) -> Desktop:
        """Connects `user`'s saved desktop `id`, restarting its session if any; the caller holds its lock. Returns once the
        display is up, before an RDP sign-in completes. LookupError if there's no such desktop; ComputerError (with
        its reason) if it can't connect here; SealError if its password can't be unsealed, with its session left as
        it was."""
        spec = await self.store.get(user, id)
        if spec is None:
            raise LookupError(f"no saved computer {id!r}")
        if reason := self.refusal(spec):
            raise ComputerError(f"{spec.name} cannot connect: {REFUSALS[reason]}", reason)
        if spec.kind == "local":
            return await self._start_local(user, spec)
        password = (await self.store.secrets(user, id)).password
        if not password:  # the computer refuses it, and each try counts toward a lockout
            raise ComputerError(f"{spec.name} has no saved password: save its password first", NO_PASSWORD)
        await self.disconnect(user, id)
        folder = self.folder.joinpath(*_key(user, id))
        session_folder.write(folder, spec)  # its display comes from rdp-session.sh
        try:
            await self._start_rdp(folder, spec, password)
        except OSError as error:
            raise ComputerError(f"{spec.name} did not start: {error}", START_FAILED) from None
        await self._refresh()
        if (desktop := self._desktops.get((user, id), (None, None))[1]) is None:
            raise ComputerError(f"{spec.name} did not start: see {folder / 'session.log'}", START_FAILED)
        return desktop

    async def _start_rdp(self, folder: Path, spec: DesktopSpec, password: str) -> None:
        """Starts the session's rdp-session process, then waits until it names its display, ends, or takes too long."""
        with (folder / "session.log").open("ab") as log:
            process = subprocess.Popen(
                [*self.rdp_session, str(folder), spec.address, spec.username, spec.domain],
                stdin=subprocess.PIPE, stdout=log, stderr=subprocess.STDOUT, start_new_session=True,
            )
        self._rdp_sessions.append(process)
        (folder / "pid").write_text(str(process.pid), encoding="utf-8")
        process.stdin.write(f"{password}\n".encode())
        process.stdin.close()
        deadline = time.monotonic() + CONNECT_SECONDS
        while not (folder / session_folder.DISPLAY_FILE).exists() and process.poll() is None \
                and time.monotonic() < deadline:
            await asyncio.sleep(CONNECT_POLL_SECONDS)

    async def _start_local(self, user: str, spec: DesktopSpec) -> Desktop:
        """Starts the desktop, or finds it again if it runs, and builds its Desktop."""
        await self._drop(_key(user, spec.id))
        try:
            await self.local.start(user, spec)
        except LauncherError as error:
            raise LauncherError(f"{spec.name} did not start: {error}", error.reason) from None
        await self._refresh()
        if (desktop := self._desktops.get((user, spec.id), (None, None))[1]) is None:
            raise LauncherError(f"{spec.name} did not start: its display was not found", START_FAILED)
        return desktop

    async def disconnect(self, user: str, id: str) -> None:
        """Ends the session of `user`'s desktop `id`; its state stays, and a local desktop's files. The caller holds
        its lock. ComputerError, the session left as it was, if the launcher does not stop a local desktop."""
        key = _key(user, id)
        if self.local is not None and (spec := await self.store.get(user, id)) is not None and spec.kind == "local":
            await self.local.stop(user, id)
            await self._drop(key)
            await self._refresh()
            return
        await self._drop(key)
        folder = self.folder.joinpath(*key)
        for stop in (signal.SIGTERM, signal.SIGKILL):  # a session that will not end on TERM is killed
            if not _alive(folder / "session.lock"):  # once it has ended, its pid may belong to another process
                break
            with contextlib.suppress(FileNotFoundError, ValueError, ProcessLookupError, PermissionError):
                os.killpg(int((folder / "pid").read_text()), stop)
            deadline = time.monotonic() + STOP_SECONDS
            while _alive(folder / "session.lock") and time.monotonic() < deadline:
                await asyncio.sleep(0.1)
        shutil.rmtree(folder, ignore_errors=True)
        self._rdp_sessions = [each for each in self._rdp_sessions if each.poll() is None]
        await self._refresh()

    async def delete(self, user: str, id: str) -> bool:
        """Deletes the saved desktop and its state under the run lock, so a later one of that id starts fresh. A local
        one goes with its files first, connected or not; ComputerError, all kept, if the launcher does not remove it."""
        if (spec := await self.store.get(user, id)) is None:
            return False
        with self.lock(user, id):
            if spec.kind == "local":
                if self.local is None:
                    raise LauncherError("its files can only be deleted while local computers are on", LAUNCHER_OFF)
                await self.local.remove(user, id)
                await self._drop(_key(user, id))
            # Another process may have connected it since this one last scanned.
            elif any((owner, session.spec.id) == (user, id) for session, owner in self._find()):
                raise ComputerError("this computer is connected: disconnect it first")
            deleted = await self.store.delete(user, id)
        if deleted:
            shutil.rmtree(self._state(user, id), ignore_errors=True)
        return deleted

    async def close(self) -> None:
        """Closes this process's display connections and the launcher's client; the sessions keep running."""
        for key in list(self._desktops):
            await self._drop(key)
        if self.local is not None:
            await self.local.close()
