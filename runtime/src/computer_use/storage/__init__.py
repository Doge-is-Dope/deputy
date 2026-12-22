"""Run storage: each run's events (its record; agent.trajectory writes it, agent.history reads it) and the files they
name, seen through one user's view (`Runs`). CU_DATABASE_URL picks FileRunStore (storage.files) or MongoRunStore
(storage.mongo). Logic every store shares lives here, and a ProjectStore keeps each user's projects."""

import base64
import binascii
import hashlib
import json
import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from typing import Protocol

from computer_use.files import FileStore, run_key, thread_key

FORMAT = 8
# Tag on the main agent's events. Subagents' events are untagged.
MAIN = "main"
HITS = 10  # search hits per page
BEFORE, AFTER = 20, 80  # snippet characters around the match
PAGE, MAX_PAGE = 50, 100  # conversations per page
ALL = "*"  # `conversations(project=ALL)`: any project or none

RunId = str  # UUIDv7 hex: sorts by start time, unique across stores
Thread = str  # a conversation, identified by its first run's id
TURN, TASK = "turn", "task"  # run kinds: a main-agent turn, or a task it handed off
Event = dict  # one steps.jsonl line; the store sets "time"
Cursor = str  # a page's `next`, opaque to clients


@dataclass(frozen=True)
class RunSummary:
    id: RunId
    thread: Thread
    kind: str  # TURN or TASK
    session: RunId  # its session, identified by the turn that began it (agent.session)
    parent: RunId | None  # for a task, the turn that handed it off
    goal: str  # the user message for a first turn ("" for later turns), or a task's brief
    project: str | None  # where it started, or where the user moved it
    starred: bool  # set on a first turn when the user starred the conversation
    title: str | None  # the user's title, else the generated one (agent.title)
    started: float
    actions: int  # the tasks' agents' actions, not the main agent's
    ended: float | None  # None while running, or if the runtime died
    failed: bool


@dataclass(frozen=True)
class Conversation:
    id: Thread
    project: str | None  # from its first turn
    starred: bool  # from its first turn
    title: str | None  # from the latest turn that has one
    goal: str  # its first message, shown until it has a title
    last: float  # the latest turn's start; the sort key
    latest: RunSummary


@dataclass(frozen=True)
class Page[T]:
    items: list[T]
    next: Cursor | None  # None on the last page


@dataclass(frozen=True)
class Hit:
    """A search result; `snippet` is None when only the name matched."""

    conversation: Conversation
    snippet: str | None


@dataclass(frozen=True)
class Project:
    """A user's project. Runs refer to it by id, which survives renames."""

    id: str
    name: str
    created: float


class ProjectStore(Protocol):
    async def list(self, user: str) -> list[Project]: ...  # oldest first

    async def get(self, user: str, id: str) -> Project | None: ...

    async def create(self, user: str, name: str) -> Project: ...  # or returns the user's project of that name

    async def rename(self, user: str, id: str, name: str) -> Project | None: ...  # None if missing; ValueError if taken

    async def delete(self, user: str, id: str) -> bool: ...  # only the record; the caller handles its conversations


class RunStore(Protocol):
    files: FileStore

    def of(self, user: str) -> "Runs": ...  # only that user's runs; ValueError for a malformed user id

    async def close(self) -> None: ...  # drains pending writes; closes the backend the user record stores share


class Runs(Protocol):
    user: str

    # --- writing (agent.trajectory): append is sync, so events keep their order ---
    async def create(self) -> RunId: ...

    def append(self, run: RunId, event: dict) -> Event:
        """Adds "time" and returns the event as stored. A store may write it later: reads through this view wait for
        it, and other processes see it once `flush` returns."""

    async def flush(self, run: RunId) -> None:
        """Waits until the run's events are stored. Raises the first failed write's error, only once."""

    async def keep(self, thread: Thread, data: bytes, extension: str) -> str:
        """Stores media once per conversation, named by its content, and returns the name. Awaited before the event
        that names it is appended."""

    async def has_media(self, thread: Thread, name: str) -> bool: ...

    async def put_media(self, thread: Thread, name: str, data: bytes) -> None: ...  # replaces one of the same name

    # --- reading ---
    async def events(self, run: RunId, after: int = -1, *, messages: bool = True) -> list[Event]:
        """Complete events with an index above `after`; empty for a missing or another user's run. Without `messages`
        a store may leave out the model messages, which are most of a record's bytes."""

    async def get_media(self, thread: Thread, name: str) -> bytes: ...  # FileNotFoundError if missing or another user's

    # --- conversations ---
    async def thread(self, run: RunId) -> Thread | None:
        """The run's conversation (its first run's id); None if missing, another user's, not started, or old."""

    async def runs(self, thread: Thread) -> list[RunSummary]: ...  # current format, oldest first

    async def conversations(
        self, project: str | None = ALL, before: Cursor | None = None, limit: int = PAGE, starred: bool | None = None,
    ) -> Page[Conversation]:
        """Most recently active first, after cursor `before`. `project` is an id, None for no project, or ALL;
        `starred` None means either. ValueError for a bad cursor."""

    async def delete(self, thread: Thread) -> list[RunId]:
        """Erases a conversation's records and files for good."""

    async def search(self, query: str, limit: int = HITS, before: Cursor | None = None) -> list[Hit]:
        """Conversations whose name or text contains the query (any case), newest first, after cursor `before` (a
        hit's `cursor_of`). ValueError for a bad cursor."""

    async def revision(self) -> int:
        """Changes whenever the user's list does, in any process; 0 before the first change."""


def media_name(data: bytes, extension: str) -> str:
    return f"{hashlib.sha256(data).hexdigest()[:32]}.{extension}"


class MediaFiles:
    user: str
    files: FileStore

    async def keep(self, thread: Thread, data: bytes, extension: str) -> str:
        name = media_name(data, extension)
        if not await self.has_media(thread, name):
            await self.put_media(thread, name, data)
        return name

    async def has_media(self, thread: Thread, name: str) -> bool:
        return await self.files.exists(thread_key(self.user, thread, name))

    async def put_media(self, thread: Thread, name: str, data: bytes) -> None:
        await self.files.put(thread_key(self.user, thread, name), data)

    async def get_media(self, thread: Thread, name: str) -> bytes:
        return await self.files.get(thread_key(self.user, thread, name))

    async def delete_media(self, thread: Thread) -> None:
        await self.files.delete_prefix(thread_key(self.user, thread))

    async def erase_files(self, run: RunId) -> None:
        """An erased run's files: its own, kept by older formats, and the media of the conversation it began."""
        await self.files.delete_prefix(run_key(self.user, run))
        await self.delete_media(run)


MAX_NAME = 80
# The events that change what the list shows.
LISTED = frozenset({"start", "end", "title", "project", "star"})


def supported(events: list[Event]) -> bool:
    return bool(events) and events[0].get("type") == "start" and events[0].get("v") == FORMAT


def project_name(name: object) -> str:
    """The name with spaces collapsed and cut; ValueError if empty."""
    kept = " ".join(name.split())[:MAX_NAME].rstrip() if isinstance(name, str) else ""
    if not kept:
        raise ValueError("a project needs a name")
    return kept


# A run's row: what every store keeps to list it. The file store folds `run_change` over a whole record; a database
# applies each change as its event is appended.
Row = dict
# The event fields `run_change` reads, so a store can load only those.
CHANGE_FIELDS = ("type", "v", "time", "thread", "kind", "session", "parent", "goal", "project", "starred", "text", "by",
                 "agent", "stop_reason")


@dataclass(frozen=True)
class RunChange:
    set: Row = field(default_factory=dict)
    add: dict[str, int] = field(default_factory=dict)
    starts: bool = False  # this event starts the row
    refolds: bool = False  # the conversation must be folded again


def run_change(event: Event) -> RunChange | None:
    """The change an event makes to its run's row, or None if the row doesn't show it."""
    match event["type"]:
        case "start" if event.get("v") == FORMAT:
            return RunChange({
                "v": FORMAT, "thread": event["thread"], "kind": event["kind"], "session": event["session"],
                "parent": event.get("parent"), "goal": event["goal"], "project": event.get("project"), "starred": False,
                "user_title": None, "runtime_title": None, "started": event["time"], "ended": None, "failed": False,
                "actions": 0,
            }, starts=True, refolds=True)
        case "title":
            by = "user_title" if event.get("by") == "user" else "runtime_title"
            return RunChange({by: event["text"]}, refolds=True)
        case "project":
            return RunChange({"project": event.get("project")}, refolds=True)
        case "star":
            return RunChange({"starred": event["starred"]}, refolds=True)
        case "end":
            return RunChange({"ended": event["time"], "failed": event.get("stop_reason") == "error"})
        case "action" if event.get("agent") != MAIN:
            return RunChange(add={"actions": 1})
    return None


def row_of(events: Iterable[Event]) -> Row | None:
    """The row the events make; None for a record not in the current format."""
    row = None
    for event in events:
        change = run_change(event)
        if change is None or (row is None and not change.starts):
            continue
        row = {} if change.starts else row
        row |= change.set
        for name, count in change.add.items():
            row[name] += count
    return row


def summary_of(run: RunId, row: Row) -> RunSummary:
    return RunSummary(
        id=run, thread=row["thread"], kind=row["kind"], session=row["session"], parent=row["parent"],
        goal=row["goal"], project=row["project"], starred=row["starred"],
        title=row["user_title"] if row["user_title"] is not None else row["runtime_title"],
        started=row["started"], actions=row["actions"], ended=row["ended"], failed=row["failed"],
    )


def summarize(run: RunId, events: list[Event]) -> RunSummary:
    return summary_of(run, row_of(events))


def conversations_of(summaries: Iterable[RunSummary]) -> list[Conversation]:
    """Groups turns into conversations, most recently active first. Tasks are not listed."""
    by_thread: dict[Thread, list[RunSummary]] = {}
    for summary in summaries:
        if summary.kind == TURN:
            by_thread.setdefault(summary.thread, []).append(summary)
    found = []
    for thread, runs in by_thread.items():
        runs.sort(key=lambda run: (run.started, run.id))
        first, latest = runs[0], runs[-1]
        title = next((run.title for run in reversed(runs) if run.title), None)
        found.append(Conversation(
            id=thread, project=first.project, starred=first.starred, title=title, goal=first.goal,
            last=latest.started, latest=latest,
        ))
    found.sort(key=lambda each: (each.last, each.id), reverse=True)
    return found


def page_of(
    conversations: list[Conversation], project: str | None, before: Cursor | None, limit: int,
    starred: bool | None = None,
) -> Page[Conversation]:
    """A page of `conversations_of`'s list, as `Runs.conversations` returns it."""
    limit = page_limit(limit)
    listed = [
        each for each in conversations
        if (project == ALL or each.project == project) and (starred is None or each.starred == starred)
    ]
    if before is not None:
        last, thread = decode_cursor(before)
        listed = [each for each in listed if (each.last, each.id) < (last, thread)]
    items = listed[:limit]
    return Page(items, encode_cursor(items[-1].last, items[-1].id) if len(listed) > limit else None)


def page_limit(limit: int) -> int:
    return max(1, min(limit, MAX_PAGE))


def encode_cursor(last: float, thread: Thread) -> Cursor:
    return base64.urlsafe_b64encode(json.dumps([last, thread]).encode()).decode()


def cursor_of(conversation: Conversation) -> Cursor:
    """The conversation's position in the list. The next page of a list or a search starts after it."""
    return encode_cursor(conversation.last, conversation.id)


def decode_cursor(cursor: Cursor) -> tuple[float, Thread]:
    """A cursor's (last, id); the next page lists what sorts strictly below it. ValueError for a bad cursor."""
    try:
        last, thread = json.loads(base64.urlsafe_b64decode(cursor))
    except (ValueError, TypeError, binascii.Error) as error:
        raise ValueError("not a cursor") from error
    if not isinstance(last, int | float) or not isinstance(thread, str):
        raise ValueError("not a cursor")
    return last, thread


def named(title: str | None, goal: str, query: str) -> bool:
    return query.lower() in (title or goal).lower()


def said(events: list[Event]) -> Iterator[str]:
    """What search reads of a run: the user's messages and the main agent's words."""
    return (text for event in events if (text := said_of(event)) is not None)


def said_of(event: Event) -> str | None:
    """The text search and conversation reads take from one event, or None. A task's brief is left out."""
    match event["type"]:
        case "start" if event.get("kind") == TURN:
            return event["goal"] or None
        case "message":
            return event["text"]
        case "model" if event.get("agent") == MAIN:
            return event["text"]
    return None


def snippet(texts: Iterable[str], query: str) -> str | None:
    """The text around the first match on one line, with "…" at cuts; None without a match."""
    pattern = re.compile(re.escape(query), re.IGNORECASE)
    for text in texts:
        if match := pattern.search(text):
            start, end = max(0, match.start() - BEFORE), match.end() + AFTER
            words = " ".join(text[start:end].split())
            return ("…" if start > 0 else "") + words + ("…" if end < len(text) else "")
    return None
