"""Short rules the agent learned per user from corrections or confirmed non-obvious approaches, each with why and
when it applies. Personal, or a project's (told only to that project's conversations). Written through
middleware.memory, edited on the page (routes), stored by memory.files or memory.mongo."""

import re
import time
from dataclasses import dataclass
from typing import Literal, Protocol, get_args

# What taught a memory: a steering message, a declined step's reason, a takeover, or anything else the user said.
Kind = Literal["steer", "decline", "takeover", "said"]
KINDS = get_args(Kind)
# Changed by the user on the page or by the agent replacing it.
EDITABLE = ("text", "why", "applies")
MEMORY_ID = re.compile(r"[0-9a-z]{1,64}")
# A rule is a sentence or two, not a document.
MAX_TEXT = 500


def memory_text(value: str) -> str:
    """Collapsed to one line and cut to MAX_TEXT."""
    return " ".join(value.split())[:MAX_TEXT].rstrip()


@dataclass(frozen=True)
class Source:
    thread: str
    run: str
    kind: Kind


@dataclass(frozen=True)
class Memory:
    id: str
    user: str
    project: str | None  # None: personal, told everywhere
    text: str
    why: str  # the correction as the user gave it, or a declined step's note
    applies: str  # the kind of task, app or site
    source: Source
    created: float
    updated: float
    uses: int = 0  # how many tasks it was passed to
    last_used: float | None = None


def updated_fields(fields: dict[str, str], source: Source | None, project: str | None) -> dict:
    changes: dict = {name: value for name, value in fields.items() if name in EDITABLE}
    # Relearning a rule updates its scope and source together; page edits keep both.
    if source is not None:
        changes.update(source=source, project=project)
    changes["updated"] = time.time()
    return changes


class MemoryStore(Protocol):
    async def list(self, user: str) -> list[Memory]:
        """Personal and every project's, oldest first."""

    async def get(self, user: str, id: str) -> Memory | None: ...

    async def save(self, memory: Memory) -> None:
        """Write the whole memory: a new one, or one restored after deletion."""

    async def update(self, user: str, id: str, *, source: Source | None = None,
                     project: str | None = None, **fields: str) -> Memory | None:
        """A new source also changes the scope. Must preserve concurrent usage updates."""

    async def delete(self, user: str, id: str) -> bool: ...

    async def reset(self, user: str) -> int: ...  # returns how many were deleted

    async def used(self, user: str, ids: list[str]) -> None:
        """Count one use of each, for the page and for a later cleanup."""
