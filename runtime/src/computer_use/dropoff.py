"""How files pass between the conversation and where tasks work. A drop-off puts the attachments where a task finds
them (the code runner's in tools.coding); an exchange is a computer's two-way drop-off (Windows in native.files), from
which `fetch` brings a file back. Attached names each attachment once and places the ones a task needs. Agents use
exchanges only through this interface, so a new kind of computer needs only its own exchange."""

import asyncio
import base64
import logging
import re
from collections.abc import Awaitable, Callable, Iterable, Sequence
from functools import partial
from typing import Protocol

from computer_use.attachments import unique
from computer_use.prompts import notes
from computer_use.storage import media_name
from computer_use.tools.common import extension_of

logger = logging.getLogger(__name__)


# The most a file brought back may hold, as the code runner and Windows Tools accept.
MAX_BYTES = 32 * 2**20
# What a file name an agent gives may not hold: separators, control characters, and direction overrides, which make a
# name show as another.
NOT_IN_NAMES = re.compile(r"[/\\\x00-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]")


class NotPlaced(Exception):
    """A file a drop-off could not place, and why; the others still go."""


class NotTaken(Exception):
    """A file an exchange could not give back, or a folder it could not make, and why."""


class NotYet(Exception):
    """Files can't move now, but may later in the same task, as when the computer's host has not started; and why."""


Load = Callable[[], Awaitable[bytes]]


class DropOff(Protocol):
    """Where a task finds the conversation's attachments, in one folder per conversation. A file already there is never
    replaced, so what the user or an agent changed in it stays. An attachment's name was made one component as it was
    uploaded (attachments.checked)."""

    async def place(self, thread: str, name: str, load: Load) -> str: ...  # where the agent finds it


class Exchange(DropOff, Protocol):
    """A computer's drop-off that also gives files back, for the user."""

    async def take(self, thread: str, name: str) -> bytes: ...  # at most MAX_BYTES + 1; NotTaken when it can't

    async def folder(self, thread: str) -> str: ...  # made if missing; the path the agent there sees


class NoExchange:
    """A computer files cannot move to or from, and why."""

    def __init__(self, why: str):
        self.why = why

    async def place(self, thread: str, name: str, load: Load) -> str:
        raise NotPlaced(self.why)

    async def take(self, thread: str, name: str) -> bytes:
        raise NotTaken(self.why)

    async def folder(self, thread: str) -> str:
        raise NotTaken(self.why)


def checked_name(name: str) -> str:
    """The name an agent gives of a file in a folder: one component, at most 255 UTF-8 bytes, showing as it is. Checked
    here so no exchange sees a path; each also keeps its own system's rules. ValueError otherwise."""
    if not name.strip() or name in (".", "..") or NOT_IN_NAMES.search(name) or len(name.encode()) > 255:
        raise ValueError(notes.not_a_name(name))
    return name


async def fetch(exchange: Exchange, thread: str, name: str) -> bytes:
    """A file from the conversation's folder in `exchange`, its name checked and its size capped."""
    try:
        checked_name(name)
    except ValueError as error:
        raise NotTaken(str(error)) from None
    data = await exchange.take(thread, name)
    if len(data) > MAX_BYTES:
        raise NotTaken(notes.too_big(name, MAX_BYTES))
    return data


class Attached:
    """The conversation's attachments, each under the name it is placed by: the user's, or numbered when a later file of
    that name (case aside) differs, as report (2).xlsx, so no placed file is replaced and each placed name means one
    content; the same file attached again under its name is the same file. A name the main agent gives means the
    latest file of that name, as read_attachment reads it; that file is the one placed, and the task is told it by that
    name. Earlier files come from the conversation's `logs`, this message's from `media`."""

    def __init__(self, files, thread: str, logs: Sequence, media: Sequence[dict]):
        self.thread = thread
        self.loads: dict[str, Load] = {}  # by placed name
        self.latest: dict[str, str] = {}  # the placed name of the latest file of each name
        by_content: dict[tuple[str, str], str] = {}  # by name and content
        taken: set[str] = set()

        def add(name: str, key: str, load: Load) -> None:
            if (placed := by_content.get((name, key))) is None:
                placed = by_content[name, key] = unique(name, taken)
                self.loads[placed] = load
            self.latest[name] = placed

        for log in logs:
            for event in log.events:
                for each in event.get("attachments", ()) if event.get("type") == "input" else ():
                    add(each["name"], each["file"], partial(files.get_media, thread, each["file"]))
        for block in media:
            data = base64.b64decode(block["base64"])
            add(block["filename"], media_name(data, extension_of(block)), partial(asyncio.sleep, 0, data))
        self._lock = asyncio.Lock()  # tasks starting together place each file once

    def names(self) -> list[str]:
        """The names the main agent knows the files by."""
        return list(self.latest)

    async def place(self, dropoff: DropOff, names: Iterable[str] | None = None) -> tuple[list[str], list[str]]:
        """Places the latest file of each of these names (of every name for None) unless it is there. Returns a line for
        each placed file saying where it is, and one for each that could not be placed saying why."""
        placed, missed = [], []
        async with self._lock:
            for name in dict.fromkeys(self.latest if names is None else names):
                file = self.latest[name]
                try:
                    where = await dropoff.place(self.thread, file, self.loads[file])
                    placed.append(notes.placed_at(name, where))
                except (ValueError, FileNotFoundError, NotPlaced) as error:
                    logger.warning("Could not place %s for %s: %s", file, self.thread, error)
                    missed.append(notes.not_placed(name, str(error)))
        return placed, missed
