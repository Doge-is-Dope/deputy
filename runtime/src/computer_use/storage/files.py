"""Runs stored as folders: data/users/<user>/runs/<id>/steps.jsonl, one event per line. The user's folder also holds
projects.json and desktops.json (each rewritten under a lock) and a `revision` file whose mtime shows other processes'
changes. Records are parsed in a worker thread; appends stay on the event loop to keep their order."""

import asyncio
import fcntl
import json
import os
import shutil
import time
import uuid
from collections.abc import Callable
from dataclasses import asdict, replace
from pathlib import Path

from computer_use.users import user_id
from computer_use.files import FileStore
from computer_use.files.local import atomic_write
from computer_use.storage.desktops import (
    KINDS, DesktopNameTaken, DesktopSpec, Sealer, Secrets, record, secrets_of, spec_of,
)
from computer_use.storage import (
    ALL, HITS, LISTED, PAGE, Conversation, Cursor, Event, Hit, Page, Project, MediaFiles, RunId, RunSummary, Thread,
    conversations_of, decode_cursor, named, page_of, project_name, said, snippet, summarize, supported,
)


class FileRunStore:
    def __init__(self, data_dir: Path, files: FileStore):
        self.folder = data_dir / "users"
        self.files = files
        self._views: dict[str, FileRuns] = {}  # per user, with its caches

    def of(self, user: str) -> "FileRuns":
        if user not in self._views:
            self._views[user] = FileRuns(self.folder / user_id(user), user, self.files)
        return self._views[user]

    async def close(self) -> None:
        pass

    async def users(self) -> list[str]:
        """Every user with a folder."""
        return sorted(path.name for path in self.folder.iterdir() if path.is_dir()) if self.folder.is_dir() else []

    async def rebuild(self, user: str) -> tuple[int, int, int]:
        """Erases the user's older-format runs, which can't be deleted otherwise, and returns counts of runs,
        conversations and erased runs. Records are read each time, so there is nothing to rebuild."""
        view = self.of(user)
        old = await asyncio.to_thread(view._older)
        await view._erase(old)
        for run in old:
            await view.erase_files(run)
        summaries = await view._scanned()
        return len(summaries), len(conversations_of(summaries)), len(old)


class FileRuns(MediaFiles):
    def __init__(self, folder: Path, user: str, files: FileStore):
        self.user = user
        self.folder = folder
        self.files = files
        self.root = folder / "runs"
        self.revision_path = folder / "revision"
        # Keyed on the record's mtime and size.
        self._summaries: dict[RunId, tuple[tuple[int, int], RunSummary]] = {}
        # The scan in progress and its starting revision; lists requested meanwhile share it.
        self._scan: tuple[int, asyncio.Future[list[RunSummary]]] | None = None
        self._last_revision = 0  # last written, in ns

    def _folder(self, run: RunId) -> Path:
        return self.root / run

    def _record(self, run: RunId) -> Path:
        return self._folder(run) / "steps.jsonl"

    async def create(self) -> RunId:
        run = uuid.uuid7().hex
        self._folder(run).mkdir(parents=True)
        self._touch()
        return run

    def append(self, run: RunId, event: dict) -> Event:
        event = {"time": time.time(), **event}
        with self._record(run).open("a", encoding="utf-8") as file:
            file.write(json.dumps(event, ensure_ascii=False) + "\n")
        if event["type"] in LISTED:
            self._touch()
        return event

    async def flush(self, run: RunId) -> None:
        """Appends are written as they are made."""

    async def events(self, run: RunId, after: int = -1, *, messages: bool = True) -> list[Event]:
        events = await asyncio.to_thread(self._events, self._record(run), after)
        return events if messages else [{key: value for key, value in event.items() if key != "message"} for event in events]

    async def thread(self, run: RunId) -> Thread | None:
        first = await asyncio.to_thread(self._first, self._record(run))
        return first[0]["thread"] if supported(first) else None

    @staticmethod
    def _first(path: Path) -> list[Event]:
        """The first event as a one-item list; empty until the first line is complete."""
        try:
            with path.open(encoding="utf-8") as file:
                line = file.readline()
        except (FileNotFoundError, NotADirectoryError):
            return []
        return [json.loads(line)] if line.endswith("\n") else []

    @staticmethod
    def _events(path: Path, after: int = -1) -> list[Event]:
        return FileRuns._parse(FileRuns._read(path), after)

    @staticmethod
    def _read(path: Path) -> str:
        try:
            return path.read_text(encoding="utf-8")
        except (FileNotFoundError, NotADirectoryError):
            return ""

    @staticmethod
    def _parse(text: str, after: int = -1) -> list[Event]:
        lines = text.split("\n")[:-1]  # drop a partial last line
        return [json.loads(line) for line in lines[after + 1:] if line]

    async def runs(self, thread: Thread) -> list[RunSummary]:
        summaries = await self._scanned()
        return sorted((each for each in summaries if each.thread == thread), key=lambda each: (each.started, each.id))

    async def conversations(
        self, project: str | None = ALL, before: Cursor | None = None, limit: int = PAGE, starred: bool | None = None,
    ) -> Page[Conversation]:
        return page_of(conversations_of(await self._scanned()), project, before, limit, starred)

    async def _scanned(self) -> list[RunSummary]:
        """Every run's summary. Concurrent lists share one scan unless the list changed after it started."""
        revision = await self.revision()
        if self._scan is None or self._scan[0] != revision or self._scan[1].done():
            self._scan = (revision, asyncio.ensure_future(asyncio.to_thread(self._summarize)))
        return await asyncio.shield(self._scan[1])

    def _summarize(self) -> list[RunSummary]:
        items = []
        for path in self.root.glob("*/steps.jsonl") if self.root.is_dir() else ():
            run = path.parent.name
            try:
                stat = path.stat()
            except (FileNotFoundError, NotADirectoryError):
                continue  # deleted meanwhile
            key = (stat.st_mtime_ns, stat.st_size)
            cached = self._summaries.get(run)
            if cached is None or cached[0] != key:
                events = self._events(path)
                if not supported(events):
                    continue
                cached = self._summaries[run] = (key, summarize(run, events))
            items.append(cached[1])
        return items

    async def delete(self, thread: Thread) -> list[RunId]:
        runs = [each.id for each in await self.runs(thread)]
        await self._erase(runs)
        if runs:
            await self.delete_media(thread)
        return runs

    async def _erase(self, runs: list[RunId]) -> None:
        for run in runs:
            # The record goes first, so a crash leaves stray files rather than a record naming missing ones.
            await asyncio.to_thread(shutil.rmtree, self._folder(run), ignore_errors=True)
            self._summaries.pop(run, None)
        if runs:
            self._touch()

    def _older(self) -> list[RunId]:
        """Runs with an older-format record. A folder without one (an older database run's files) doesn't count."""
        paths = self.root.glob("*/steps.jsonl") if self.root.is_dir() else ()
        return [path.parent.name for path in paths if not supported(self._events(path))]

    async def search(self, query: str, limit: int = HITS, before: Cursor | None = None) -> list[Hit]:
        return await asyncio.to_thread(self._search, query, limit, before and decode_cursor(before))

    def _search(self, query: str, limit: int, before: tuple[float, Thread] | None) -> list[Hit]:
        """Newest first. A record whose raw text lacks the query is skipped without parsing."""
        written = json.dumps(query, ensure_ascii=False)[1:-1].lower()
        summaries = self._summarize()
        runs_of: dict[Thread, list[RunId]] = {}
        for each in sorted(summaries, key=lambda each: (each.started, each.id)):
            runs_of.setdefault(each.thread, []).append(each.id)
        hits: list[Hit] = []
        for conversation in conversations_of(summaries):
            if len(hits) == limit:
                break
            if before is not None and (conversation.last, conversation.id) >= before:
                continue
            found = None
            for run in reversed(runs_of[conversation.id]):  # latest match first
                text = self._read(self._record(run))
                if written in text.lower() and (found := snippet(said(self._parse(text)), query)):
                    break
            if found or named(conversation.title, conversation.goal, query):
                hits.append(Hit(conversation, found))
        return hits

    async def revision(self) -> int:
        try:
            return self.revision_path.stat().st_mtime_ns
        except FileNotFoundError:
            return 0

    def _touch(self) -> None:
        """Moves the revision forward, even within one clock tick."""
        self.folder.mkdir(parents=True, exist_ok=True)
        self.revision_path.touch()
        self._last_revision = max(time.time_ns(), self._last_revision + 1)
        os.utime(self.revision_path, ns=(self._last_revision, self._last_revision))


def _rows(path: Path) -> list[dict]:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return []


def _desktops(path: Path) -> list[dict]:
    """The desktops' rows, without kinds saved by earlier versions (x11), which the next write drops."""
    return [row for row in _rows(path) if row["kind"] in KINDS]


def _projects(path: Path) -> list[Project]:
    return [Project(**row) for row in _rows(path)]


async def _edit[T, R](path: Path, read: Callable[[Path], list[T]], change: Callable[[list[T]], R]) -> R:
    """Reads, edits and rewrites the file under a file lock, waited for in a thread."""
    def apply() -> R:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.with_suffix(".lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            rows = read(path)
            result = change(rows)
            atomic_write(path, json.dumps(rows, default=asdict, ensure_ascii=False).encode("utf-8"))
            return result

    return await asyncio.to_thread(apply)


class FileProjectStore:
    def __init__(self, data_dir: Path):
        self.users = data_dir / "users"

    def _path(self, user: str) -> Path:
        return self.users / user_id(user) / "projects.json"

    async def list(self, user: str) -> list[Project]:
        return _projects(self._path(user))

    async def get(self, user: str, id: str) -> Project | None:
        return next((each for each in await self.list(user) if each.id == id), None)

    async def create(self, user: str, name: str) -> Project:
        name = project_name(name)

        def add(projects: list[Project]) -> Project:
            if found := next((each for each in projects if each.name == name), None):
                return found
            project = Project(uuid.uuid4().hex, name, time.time())
            projects.append(project)
            return project

        return await _edit(self._path(user), _projects, add)

    async def rename(self, user: str, id: str, name: str) -> Project | None:
        name = project_name(name)

        def rename(projects: list[Project]) -> Project | None:
            index = next((n for n, each in enumerate(projects) if each.id == id), None)
            if index is None:
                return None
            if any(each.name == name and each.id != id for each in projects):
                raise ValueError(f"another project is named {name}")
            projects[index] = renamed = replace(projects[index], name=name)
            return renamed

        return await _edit(self._path(user), _projects, rename)

    async def delete(self, user: str, id: str) -> bool:
        def remove(projects: list[Project]) -> bool:
            index = next((n for n, each in enumerate(projects) if each.id == id), None)
            if index is not None:
                del projects[index]
            return index is not None

        return await _edit(self._path(user), _projects, remove)


class FileDesktopStore:
    """Each user's desktops in data/users/<user>/desktops.json, with their secrets sealed."""

    def __init__(self, data_dir: Path, sealer: Sealer | None):
        self.users = data_dir / "users"
        self.sealer = sealer

    def _path(self, user: str) -> Path:
        return self.users / user_id(user) / "desktops.json"

    async def list(self, user: str) -> list[DesktopSpec]:
        return [spec_of(each) for each in _desktops(self._path(user))]

    async def get(self, user: str, id: str) -> DesktopSpec | None:
        return next((each for each in await self.list(user) if each.id == id), None)

    async def save(self, user: str, spec: DesktopSpec, secrets: Secrets = Secrets()) -> DesktopSpec:
        def write(stored: list[dict]) -> DesktopSpec:
            index = next((n for n, each in enumerate(stored) if each["id"] == spec.id), None)
            kept = record(user, spec, secrets, None if index is None else stored[index], self.sealer)
            if any(row["name"] == kept["name"] and row["id"] != spec.id for row in stored):
                raise DesktopNameTaken(kept["name"])
            if index is None:
                stored.append(kept)
            else:
                stored[index] = kept
            return spec_of(kept)

        return await _edit(self._path(user), _desktops, write)

    async def secrets(self, user: str, id: str) -> Secrets:
        found = next((each for each in _desktops(self._path(user)) if each["id"] == id), None)
        return secrets_of(found, user, self.sealer) if found else Secrets("", "")

    async def delete(self, user: str, id: str) -> bool:
        def remove(stored: list[dict]) -> bool:
            index = next((n for n, each in enumerate(stored) if each["id"] == id), None)
            if index is not None:
                del stored[index]
            return index is not None

        return await _edit(self._path(user), _desktops, remove)
