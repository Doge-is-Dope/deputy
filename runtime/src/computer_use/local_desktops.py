"""Linux desktops this host starts: the desktop launcher's client (desktop-launcher/server.py), LocalDesktops, which
gives each running desktop a session here, and LocalExchange, its shared folder. A desktop's display socket is in its
own folder of the desktops volume; a session links a display number of its own, from FIRST_DISPLAY up, to it, so
X11Computer reaches it as any display."""

import asyncio
import contextlib
import hashlib
import itertools
import os
import re
import shutil
import socket
import stat
import time
import uuid
from pathlib import Path

import httpx

from computer_use import session_folder
from computer_use.computers import HOST_FULL, LAUNCHER_OFF, START_FAILED, ComputerError
from computer_use.dropoff import MAX_BYTES, Load, NotPlaced, NotTaken
from computer_use.prompts import notes
from computer_use.storage.desktops import DesktopSpec, desktop_key

FIRST_DISPLAY = 1000  # RDP sessions' displays count up from 0
# A change may wait behind others, each under a minute: well over that, so the runtime never gives up on a start the
# launcher still carries out.
CHANGE_SECONDS = 240.0
# Whether the launcher is up: a connection to its socket, given this long, its answer reused this long (the page polls
# every second).
REACH_SECONDS = 0.2
REACHED_SECONDS = 2.0
CODES = frozenset({START_FAILED, HOST_FULL})  # the launcher's codes that are reasons
SHARED = "/home/desktop/Shared"  # where a desktop has its folder of the files volume (the launcher mounts it)
CONVERSATION = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,99}")  # a conversation's id, as the code runner's ID


class LauncherError(ComputerError):
    """The launcher did not do what it was asked; `reason` says why when it is known."""


class DesktopLauncher:
    """The launcher over its Unix socket. Failures are LauncherError: launcher_off when it does not answer; host_full;
    start_failed for any other failed start."""

    def __init__(self, path: str, displays: Path = Path("/desktops")):
        self.socket = Path(path)
        self.displays = displays  # the desktops volume, as mounted here
        self._client = httpx.AsyncClient(base_url="http://desktop-launcher",
                                         transport=httpx.AsyncHTTPTransport(uds=path))
        self._reached = (-REACHED_SECONDS, False)  # when last asked, and the answer

    def reachable(self) -> bool:
        """Whether the launcher takes a connection on its socket: a stopped one leaves the socket's file behind."""
        asked, up = self._reached
        if time.monotonic() - asked >= REACHED_SECONDS:
            with socket.socket(socket.AF_UNIX) as probe:
                probe.settimeout(REACH_SECONDS)
                try:
                    probe.connect(str(self.socket))
                    up = True
                except OSError:
                    up = False
            self._reached = (time.monotonic(), up)
        return up

    def display_socket(self, key: str) -> Path:
        return self.displays / key / "X0"

    async def start(self, key: str) -> str:
        """Starts the desktop unless it runs; returns, once its display is open, when it started."""
        return str((await self._request("/start", {"key": key})).get("started_at", ""))

    async def stop(self, key: str) -> None:
        """Stops the desktop; its files stay."""
        await self._request("/stop", {"key": key})

    async def remove(self, key: str) -> None:
        """The desktop with its files."""
        await self._request("/remove", {"key": key})

    async def _request(self, path: str, body: dict) -> dict:
        failed = START_FAILED if path == "/start" else ""  # the reason when the launcher's own does not say
        try:
            response = await self._client.post(path, json=body, timeout=CHANGE_SECONDS)
        except httpx.TimeoutException:
            raise LauncherError("the desktop launcher did not answer in time", failed) from None
        except httpx.TransportError as error:
            raise LauncherError(f"the desktop launcher is not running ({type(error).__name__})", LAUNCHER_OFF) from None
        try:
            data = response.json()
        except ValueError:
            data = None
        if not isinstance(data, dict):
            if response.status_code == 200:
                raise LauncherError("the desktop launcher answered in another shape", failed)
            data = {}
        if response.status_code != 200:
            detail = data.get("error") or f"HTTP {response.status_code}"
            log = f"\n{data['log']}" if data.get("log") else ""
            code = data.get("code")
            raise LauncherError(f"the desktop launcher: {detail}{log}", code if code in CODES else failed)
        return data

    async def close(self) -> None:
        await self._client.aclose()


class LocalExchange:
    """A local desktop's ~/Shared: its folder of the files volume, root's, holding one folder per conversation, the
    desktop user's. The desktop is trusted with nothing in those: every access runs from the volume's root by open
    folders, following no link, and reads only regular files. File names come as one component (attachments.checked,
    dropoff.checked_name). It cannot move a conversation's folder, as its own is root's, nor reach another desktop's.
    A stopped desktop's folder is still there."""

    OWNED_BY = 0  # whose a desktop's folder is, as the launcher makes it
    USER = GROUP = 1000  # the desktop's user and group, whose the conversations' folders and placed files are

    def __init__(self, root: Path, key: str):
        self.root = root
        self.key = key

    async def place(self, thread: str, name: str, load: Load) -> str:
        try:
            if not await asyncio.to_thread(self._has, thread, name):  # saves reading a file that would stay unused
                await asyncio.to_thread(self._write, thread, name, await load())
        except (OSError, NotTaken) as error:
            raise NotPlaced(str(error)) from None
        return f"{SHARED}/{thread}/{name}"

    async def take(self, thread: str, name: str) -> bytes:
        try:
            return await asyncio.to_thread(self._read, thread, name)
        except OSError as error:  # such as a full disk or a failing one: said, not a failed task
            raise NotTaken(str(error)) from None

    async def folder(self, thread: str) -> str:
        try:
            os.close(await asyncio.to_thread(self._conversation, thread, True))
        except OSError as error:
            raise NotTaken(str(error)) from None
        return f"{SHARED}/{thread}"

    def _conversation(self, thread: str, make: bool) -> int:
        """The conversation's folder, open, and the desktop user's; made if `make` and missing, else FileNotFoundError."""
        if not CONVERSATION.fullmatch(thread):
            raise NotTaken(notes.not_a_conversation(thread))
        try:
            own = _open_folder(self.key, os.open(self.root, os.O_RDONLY | os.O_DIRECTORY))
        except FileNotFoundError:  # the launcher makes it as the desktop starts
            raise NotTaken(notes.NO_SHARED) from None
        try:
            if os.fstat(own).st_uid != self.OWNED_BY:
                raise NotTaken(notes.NO_SHARED)
            if make:
                with contextlib.suppress(FileExistsError):
                    os.mkdir(thread, 0o755, dir_fd=own)
            folder = os.open(thread, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=own)
        finally:
            os.close(own)
        if make:  # each time, so a runtime stopped between making and giving it leaves no folder of root's
            os.fchown(folder, self.USER, self.GROUP)
        return folder

    def _has(self, thread: str, name: str) -> bool:
        folder = self._conversation(thread, True)
        try:
            os.stat(name, dir_fd=folder, follow_symlinks=False)
            return True
        except FileNotFoundError:
            return False
        finally:
            os.close(folder)

    def _read(self, thread: str, name: str) -> bytes:
        try:
            folder = self._conversation(thread, False)
        except FileNotFoundError:  # nothing was put there yet
            raise NotTaken(notes.no_such_file(name)) from None
        try:
            # Non-blocking, so a FIFO the desktop made opens at once, to be refused as no regular file.
            file = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=folder)
        except FileNotFoundError:
            raise NotTaken(notes.no_such_file(name)) from None
        except OSError:  # a link (ELOOP) or anything else that won't open as a file
            raise NotTaken(notes.not_a_file(name)) from None
        finally:
            os.close(folder)
        found = os.fstat(file)
        if not stat.S_ISREG(found.st_mode) or found.st_size > MAX_BYTES:
            os.close(file)
            raise NotTaken(notes.too_big(name, MAX_BYTES) if stat.S_ISREG(found.st_mode) else notes.not_a_file(name))
        with os.fdopen(file, "rb") as opened:
            return opened.read(MAX_BYTES + 1)  # a file still growing is refused by its length (dropoff.fetch)

    def _write(self, thread: str, name: str, data: bytes) -> None:
        """Written under a temporary name and linked under its own, so it appears whole, and one there stays."""
        folder = self._conversation(thread, True)
        temporary = f".placing-{uuid.uuid4().hex}"
        try:
            file = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o644, dir_fd=folder)
            with os.fdopen(file, "wb") as opened:
                opened.write(data)
                os.fchown(file, self.USER, self.GROUP)
            with contextlib.suppress(FileExistsError):
                os.link(temporary, name, src_dir_fd=folder, dst_dir_fd=folder, follow_symlinks=False)
        finally:
            with contextlib.suppress(OSError):
                os.unlink(temporary, dir_fd=folder)
            os.close(folder)


def _open_folder(name: str, parent: int) -> int:
    """`name` in the open folder `parent`, open as a folder and not followed if a link; `parent` is closed."""
    try:
        return os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
    finally:
        os.close(parent)


class LocalDesktops:
    """Each running local desktop's session here: a folder <user>/<id>/ in `sessions` (session_folder), whose display's
    link in `links` leads to the desktop's socket. The launcher names a desktop by a key made from (user, id)."""

    LOCKED_BY = 0  # whose a display folder is once the launcher locked it, so the desktop can't change it

    def __init__(self, launcher: DesktopLauncher, sessions: Path, links: Path = Path("/tmp/.X11-unix"),
                 files: Path = Path("/desktop-files")):
        self.launcher = launcher
        self.sessions = sessions
        self.links = links  # the X socket folder
        self.files = files  # the files volume, as mounted here

    @staticmethod
    def key(user: str, id: str) -> str:
        """The launcher's name for `user`'s desktop `id`, which says nothing of either."""
        return hashlib.sha256("/".join(desktop_key(user, id)).encode()).hexdigest()[:32]

    def reachable(self) -> bool:
        return self.launcher.reachable()

    def exchange(self, user: str, id: str) -> LocalExchange:
        return LocalExchange(self.files, self.key(user, id))

    def live(self, user: str, id: str, display: str) -> bool:
        """Whether the session's display still leads to this desktop's own socket: its link to the desktop's display
        folder, a folder the launcher locked (a start cut short leaves it the desktop's), and there a socket, not a
        link the desktop made."""
        number = display.removeprefix(":")
        try:
            target = self.launcher.display_socket(self.key(user, id))
            folder = os.lstat(target.parent)
            return number.isdigit() and os.readlink(self.links / f"X{number}") == str(target) \
                and stat.S_ISDIR(folder.st_mode) and folder.st_uid == self.LOCKED_BY \
                and stat.S_IMODE(folder.st_mode) == 0o755 and stat.S_ISSOCK(os.lstat(target).st_mode)
        except (OSError, ValueError):  # ValueError: a folder named as no user or computer is
            return False

    async def start(self, user: str, spec: DesktopSpec) -> None:
        """Starts the desktop unless it runs (its apps stay open when it does), then gives it a new session: also how a
        desktop still running after this runtime restarted is found again. The old session goes first, so a failed
        start leaves none."""
        self._detach(user, spec.id)
        self._attach(user, spec, await self.launcher.start(self.key(user, spec.id)))

    async def stop(self, user: str, id: str) -> None:
        """Stops the desktop and ends its session; its files stay. LauncherError, the session kept, if it can't."""
        await self.launcher.stop(self.key(user, id))
        self._detach(user, id)

    async def remove(self, user: str, id: str) -> None:
        """Removes the desktop with its files and ends its session. LauncherError, all kept, if it can't."""
        await self.launcher.remove(self.key(user, id))
        self._detach(user, id)

    async def close(self) -> None:
        await self.launcher.close()

    def _folder(self, user: str, id: str) -> Path:
        return self.sessions.joinpath(*desktop_key(user, id))

    def _attach(self, user: str, spec: DesktopSpec, started: str) -> None:
        """Links a display to the running desktop and writes its session, for this run of it (`started`)."""
        display = linked_display(self.links, self.launcher.display_socket(self.key(user, spec.id)))
        session_folder.write(self._folder(user, spec.id), spec, started, display)

    def _detach(self, user: str, id: str) -> None:
        """Ends the desktop's session here: its links first, so nothing still holding the display reaches it again."""
        unlink_displays(self.links, self.launcher.display_socket(self.key(user, id)))
        shutil.rmtree(self._folder(user, id), ignore_errors=True)


def display_links(links: Path) -> dict[int, str]:
    """The display links in `links` from FIRST_DISPLAY up: their numbers and targets."""
    found = {}
    for path in links.glob("X*") if links.exists() else ():
        number = path.name[1:]
        if number.isdigit() and int(number) >= FIRST_DISPLAY and path.is_symlink():
            found[int(number)] = os.readlink(path)
    return found


def linked_display(links: Path, target: Path) -> str:
    """The display (":N") whose link leads to `target`, made at the first free number if there is none. A link is
    made only if no file has its name, so processes sharing `links` never take the same number."""
    if not links.exists():
        links.mkdir(parents=True)
        links.chmod(0o1777)  # as X servers make it
    for number, found in sorted(display_links(links).items()):
        if found == str(target):
            return f":{number}"
    for number in itertools.count(FIRST_DISPLAY):
        try:
            os.symlink(target, links / f"X{number}")
            return f":{number}"
        except FileExistsError:
            continue


def unlink_displays(links: Path, target: Path) -> None:
    """Removes every display link leading to `target`."""
    for number, found in display_links(links).items():
        if found == str(target):
            (links / f"X{number}").unlink(missing_ok=True)
