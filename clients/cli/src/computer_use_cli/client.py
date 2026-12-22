"""A client for the runtime's HTTP API, used by the command line and the eval.

It knows only the API and its event format, and uses only the standard library so any Python can run it."""

import http.client
import json
import mimetypes
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

DEFAULT_URL = "http://127.0.0.1:8000"
# Sent for files whose name gives no type. Only the coding agent opens those.
ANY = "application/octet-stream"
# The runtime's attachment limits. It refuses a larger file unread, which shows as a broken pipe, so we check first.
MAX_FILES, MAX_KEPT = 5, 20 * 1024 * 1024
# A stream sends a keepalive every 15 s, so a read that waits this long means the server is gone.
READ_SECONDS = 60
# How often to poll a running session for a new log while none of its logs is streaming.
POLL_SECONDS = 0.5


class ApiError(RuntimeError):
    """The API refused a request (its status and JSON body), or could not be reached (status 0)."""

    def __init__(self, status: int, body: dict | None, message: str):
        super().__init__(message)
        self.status = status
        self.body = body or {}


@dataclass(frozen=True)
class Event:
    """One server-sent event of kind "line" (a record line, with its index), "draft", "delta", "done" or "keepalive"."""

    kind: str
    data: dict
    index: int | None = None


# send(method, url, body, headers) -> (status, response stream). Tests pass their own, so they open no sockets.
Send = Callable[[str, str, bytes | None, dict[str, str]], tuple[int, BinaryIO]]


def urllib_send(method: str, url: str, body: bytes | None, headers: dict[str, str]) -> tuple[int, BinaryIO]:
    request = urllib.request.Request(url, data=body, method=method, headers=headers)
    try:
        response = urllib.request.urlopen(request, timeout=READ_SECONDS)
    except urllib.error.HTTPError as error:  # still a response, and its body says why
        return error.code, error
    except (urllib.error.URLError, http.client.HTTPException, OSError) as error:  # refused, reset, timed out
        raise ApiError(0, None, f"cannot reach the runtime at {url}: {getattr(error, 'reason', None) or error}") from None
    return response.status, response


def parse_sse(lines: Iterable[bytes]) -> Iterator[Event]:
    """Parse server-sent events from a stream's lines. A comment line counts as a keepalive."""
    kind, index, data = None, None, []
    for raw in lines:
        line = raw.decode("utf-8").rstrip("\r\n")
        if not line:
            if data:
                yield Event(kind or "line", json.loads("\n".join(data)), index)
            kind, index, data = None, None, []
        elif line.startswith(":"):
            yield Event("keepalive", {})
        else:
            field, _, value = line.partition(":")
            value = value.removeprefix(" ")
            if field == "event":
                kind = value
            elif field == "id":
                index = int(value)
            elif field == "data":
                data.append(value)


def files_of(events: Iterable[dict]) -> list[str]:
    """The files a run's events name (action and approval screenshots, message images), in first-seen order."""
    names: list[str] = []
    for event in events:
        found = [event.get("screenshot")]
        content = event.get("message", {}).get("data", {}).get("content")
        if isinstance(content, list):
            found += [block.get("file") for block in content if isinstance(block, dict)]
        for name in found:
            if isinstance(name, str) and name not in names:
                names.append(name)
    return names


class Client:
    def __init__(self, url: str | None = None, send: Send = urllib_send, token: str | None = None):
        self.url = (url or os.environ.get("CU_API_URL") or DEFAULT_URL).rstrip("/")
        self._send = send
        # For a runtime with CU_AUTH=token, which reads the same CU_AUTH_TOKEN.
        self.token = token if token is not None else os.environ.get("CU_AUTH_TOKEN") or None

    def _open(self, method: str, path: str, body: dict | None = None, headers: dict[str, str] | None = None,
              data: bytes | None = None):
        if body is not None:
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
            headers = {"Content-Type": "application/json"} | (headers or {})
        sent = dict(headers or {})
        if self.token:
            sent["Authorization"] = f"Bearer {self.token}"
        status, stream = self._send(method, self.url + path, data, sent)
        if status >= 400:
            text = stream.read()
            stream.close()
            try:
                answer = json.loads(text)
            except ValueError:
                answer = None
            answer = answer if isinstance(answer, dict) else None
            raise ApiError(status, answer, (answer or {}).get("error") or f"HTTP {status}")
        return stream

    def _json(self, method: str, path: str, body: dict | None = None, headers: dict[str, str] | None = None,
              data: bytes | None = None):
        stream = self._open(method, path, body, headers, data)
        try:
            text = stream.read()
        finally:
            stream.close()
        return json.loads(text) if text else None

    def _bytes(self, path: str) -> bytes:
        stream = self._open("GET", path)
        try:
            return stream.read()
        finally:
            stream.close()

    def status(self) -> dict:
        return self._json("GET", "/api/status")

    def conversations(self, limit: int) -> list[dict]:
        """The most recently active conversations, `limit` at most, each with its latest run ("latest")."""
        return self._json("GET", f"/api/conversations?limit={limit}")["items"]

    def start(
        self, goal: str, *, thread: str | None = None, project: str | None = None, max_steps: int | None = None,
        computers: list[str] | None = None, agents: dict[str, dict[str, str]] | None = None, commands: bool = True,
        attachments: list[str] | None = None,
    ) -> dict:
        """Start a run ({"id", "thread"}) or join the conversation's run in progress (reply has "message").
        `computers` are saved computers, each connected when a task needs it. `project` is created if missing. Without
        `commands` the desktop agent uses only mouse and keyboard on Windows. A message with `attachments` (`upload`
        ids) can only start a run, so it gets 409 while the conversation is busy."""
        body: dict = {"goal": goal}
        if not commands:
            body["commands"] = False
        for key, value in (("thread", thread), ("project_name", project), ("max_steps", max_steps), ("agents", agents),
                           ("attachments", attachments), ("computers", computers)):
            if value is not None:
                body[key] = value
        return self._json("POST", "/api/runs", body)

    def desktops(self) -> dict:
        """The saved computers ("items") and the ids of those connected ("connected"). Passwords are never returned."""
        return self._json("GET", "/api/desktops")

    def create_desktop(self, fields: dict) -> dict:
        """Add a computer under an id the server makes, with the fields save_desktop takes. A local one is refused
        (ApiError, its `reason` a code) while none can be started."""
        return self._json("POST", "/api/desktops", fields)

    def save_desktop(self, id: str, fields: dict) -> dict:
        """Add or replace a saved computer. Its fields are name, kind ("rdp" or "local", kept as saved when left out: a
        new id is a Windows computer over RDP), address, username, domain, password and tools_url. Leaving out password
        or tools_url keeps the saved value. The reply's `reason` says why it cannot connect here, "" if it can."""
        return self._json("PUT", f"/api/desktops/{_quoted(id)}", fields)

    def connect(self, id: str) -> dict:
        return self._json("POST", f"/api/desktops/{_quoted(id)}/connect")

    def disconnect(self, id: str) -> dict:
        return self._json("POST", f"/api/desktops/{_quoted(id)}/disconnect")

    def upload(self, file: Path) -> str:
        """Upload a file for a message and return its id. ApiError 400 or 413 says why it was refused, such as an
        image over 2048 pixels on its long side, which the runtime does not shrink."""
        if file.stat().st_size > MAX_KEPT:
            raise ApiError(413, None, f"{file.name} is over {MAX_KEPT // 2**20} MB")
        mime_type = mimetypes.guess_type(file.name)[0] or ANY
        query = urllib.parse.urlencode({"name": file.name})
        return self._json("POST", f"/api/uploads?{query}", headers={"Content-Type": mime_type},
                          data=file.read_bytes())["id"]

    def events(self, run: str, after: int = -1, full: bool = False) -> Iterator[Event]:
        """Stream the run's events after index `after` until "done". `full` adds the model messages. A stream that
        ends without "done" was cut off: ask again from the last index seen."""
        headers = {"Last-Event-ID": str(after)} if after >= 0 else None
        stream = self._open("GET", f"/api/runs/{_quoted(run)}/events{'?full=1' if full else ''}", headers=headers)
        try:
            for event in parse_sse(stream):
                yield event
                if event.kind == "done":
                    return
        except (http.client.HTTPException, OSError):  # a dropped connection counts as cut off
            return
        finally:
            stream.close()

    def record(self, run: str) -> list[dict]:
        return [event.data for event in self.events(run, full=True) if event.kind == "line"]

    def start_of(self, run: str) -> dict:
        """A run's first event (its conversation and message), without waiting for the run to end."""
        events = self.events(run)
        try:
            return next(event.data for event in events if event.kind == "line")
        finally:
            events.close()

    def runs(self, thread: str) -> list[dict]:
        """A conversation's logs (its turns and its tasks), oldest first, each with its session."""
        return self._json("GET", f"/api/conversations/{_quoted(thread)}/runs")

    def stop(self, thread: str) -> None:
        """Stop the conversation's session in progress, both the main agent's turn and every task."""
        self._json("POST", f"/api/conversations/{_quoted(thread)}/stop", {})

    def stop_run(self, run: str) -> None:
        """Stop one log in progress; everything else in the session goes on. ApiError 409 if it is not in progress."""
        self._json("POST", f"/api/runs/{_quoted(run)}/stop", {})

    def control(self, desktop: str, owner: str) -> dict:
        """Give the connected desktop to "user" or "agent"."""
        return self._json("POST", f"/api/desktops/{_quoted(desktop)}/control", {"owner": owner, "by": "cli"})

    def answer(self, desktop: str, id: str, decision: str, note: str = "", by: str = "cli") -> dict:
        """Answer the desktop's step awaiting approval: "approve", or "reject" with an optional note."""
        return self._json("POST", f"/api/desktops/{_quoted(desktop)}/approval",
                          {"id": id, "decision": decision, "message": note, "by": by})

    def screen(self, desktop: str) -> bytes:
        """The connected desktop's screen now, as a PNG."""
        return self._bytes(f"/api/desktops/{_quoted(desktop)}/screen")

    def file(self, run: str, name: str) -> bytes:
        return self._bytes(f"/api/runs/{_quoted(run)}/files/{_quoted(name)}")

    def export(self, run: str, folder: Path) -> tuple[list[dict], list[str]]:
        """Write a run's record to `folder` as steps.jsonl with its files beside it, skipping files the runtime lacks.
        Return the events and the names of the files written."""
        events = self.record(run)
        folder.mkdir(parents=True, exist_ok=True)
        lines = "".join(json.dumps(event, ensure_ascii=False) + "\n" for event in events)
        (folder / "steps.jsonl").write_text(lines, encoding="utf-8")
        written = []
        for name in files_of(events):
            try:
                (folder / name).write_bytes(self.file(run, name))
            except ApiError as error:
                if error.status != 404:
                    raise
                continue
            written.append(name)
        return events, written

    def export_session(self, run: str, folder: Path) -> tuple[list[dict], list[str]]:
        """Export every log of the session `run` started into `folder`/<log id>. Return all events and files written."""
        thread = self.start_of(run)["thread"]
        events, written = [], []
        for log in [each["id"] for each in self.runs(thread) if each.get("session") == run]:
            logged, files = self.export(log, folder / log)
            events += logged
            written += [f"{log}/{name}" for name in files]
        return events, written


class Follow:
    """Follows a session's logs (main agent turns and their tasks) until it goes quiet. `run` is its first turn's id.
    Logs are read to their end one at a time, in start order, so a turn's lines stay together. A cut-off stream, or
    `lines` called again after an interrupt, resumes from the last line."""

    def __init__(self, client: Client, run: str, sleep: Callable[[float], None] = time.sleep):
        self.client, self.run, self.sleep = client, run, sleep
        self.thread: str | None = None  # known once the first line arrives
        self.logs = [run]  # in the order they began
        self.seen: dict[str, int] = {}  # index of the last line seen, per log
        self.ended: set[str] = set()

    def lines(self) -> Iterator[tuple[str, dict]]:
        while True:
            log = next((each for each in self.logs if each not in self.ended), None)
            if log is None:
                if not self.more():
                    return
                continue
            for event in self.client.events(log, self.seen.get(log, -1)):
                if event.kind == "line":
                    self.seen[log] = event.index if event.index is not None else self.seen.get(log, -1) + 1
                    if event.data.get("type") == "start" and self.thread is None:
                        self.thread = event.data["thread"]
                    yield log, event.data
                elif event.kind == "done":
                    self.ended.add(log)

    def more(self) -> bool:
        """Whether the session started a log not yet followed. Keeps polling while it runs with no new log."""
        while True:
            going = any(each.get("run") == self.run for each in self.client.status().get("running", []))
            found = sorted(
                each["id"] for each in (self.client.runs(self.thread) if self.thread else [])
                if each.get("session") == self.run and each["id"] not in self.logs
            )
            if found:
                self.logs += found
                return True
            if not going:
                return False
            self.sleep(POLL_SECONDS)


def desktop_of(status: dict, id: str | None = None) -> dict:
    """The connected desktop `id` from `status`, else the only connected one. Raises ValueError saying why if none."""
    connected = status["desktops"]
    if id is not None:
        if found := next((each for each in connected if each["id"] == id), None):
            return found
        raise ValueError(f"{id} is not connected")
    if len(connected) == 1:
        return connected[0]
    if not connected:
        raise ValueError("no computer is connected")
    raise ValueError(f"several computers are connected ({', '.join(each['id'] for each in connected)}): "
                     "name one with --desktop")


def _quoted(part: str) -> str:
    return urllib.parse.quote(part, safe="")
