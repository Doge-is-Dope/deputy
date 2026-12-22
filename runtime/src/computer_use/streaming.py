"""Delivers live run events to each viewer in order, within a size limit; a reply being written goes as a snapshot,
then updates."""

import asyncio
import json
from collections import deque
from contextlib import contextmanager
from dataclasses import dataclass

from langchain_core.messages import AIMessage, AIMessageChunk

from computer_use.replies import reply_text, web_searches, web_searching, web_sources


@dataclass(frozen=True)
class StreamEvent:
    kind: str
    data: dict
    index: int | None = None

    @property
    def size(self) -> int:
        return len(json.dumps(self.data, ensure_ascii=False).encode("utf-8"))


class Subscription:
    def __init__(self, limit: int):
        self.limit = limit
        self.pending: deque[tuple[StreamEvent, int]] = deque()
        self.bytes = 0
        self.ready = asyncio.Event()
        self.overflow = False

    def put(self, event: StreamEvent, size: int) -> None:
        if self.overflow:
            return
        if self.bytes + size > self.limit:
            # End without "done": the client reconnects from its durable cursor and gets a snapshot.
            self.pending.clear()
            self.bytes = 0
            self.overflow = True
        else:
            self.pending.append((event, size))
            self.bytes += size
        self.ready.set()

    async def get(self) -> StreamEvent:
        await self.ready.wait()
        if self.overflow:
            return StreamEvent("resync", {})
        event, size = self.pending.popleft()
        self.bytes -= size
        if not self.pending:
            self.ready.clear()
        return event


class LiveStream:
    def __init__(self, limit: int = 2 * 1024 * 1024):
        self.limit = limit
        self.subscribers: set[Subscription] = set()
        self.index = 0
        self.closed = False

    def publish(self, kind: str, data: dict, index: int | None = None) -> None:
        if self.closed:
            return
        event = StreamEvent(kind, data, index)
        if self.subscribers:
            size = event.size
            for subscriber in tuple(self.subscribers):
                subscriber.put(event, size)
                if subscriber.overflow:
                    self.subscribers.discard(subscriber)

    def record(self, event: dict) -> None:
        self.publish("line", event, self.index)
        self.index += 1

    def close(self) -> None:
        self.publish("done", {})
        self.closed = True

    @contextmanager
    def subscribe(self):
        subscriber = Subscription(self.limit)
        if self.closed:
            subscriber.put(StreamEvent("done", {}), 0)
        else:
            self.subscribers.add(subscriber)
        try:
            yield subscriber
        finally:
            self.subscribers.discard(subscriber)


class Draft:
    """The main agent's reply in the current model call, empty between calls, as the log will have it: its words with
    their sources linked, and its web searches. `call` is the call's LangGraph checkpoint namespace; `final` whether the
    model marked it the final reply. Viewers get "draft" at each (re)start and change of searches, then "delta" pieces
    while the words only grow. A paused reply that is resumed (middleware.resume) is a new call in the same namespace,
    whose blocks count from the start again: they follow the paused one's rather than merge into them."""

    def __init__(self):
        self.stream = LiveStream()
        self.clear()

    def add(self, call: str, chunk: AIMessageChunk) -> None:
        started = call != self.call
        if started:
            self.clear()
            self.call = call
        if self.reply is not None and chunk.id and chunk.id != self.reply.id:
            self.paused += self.reply.content if isinstance(self.reply.content, list) else [self.reply.content]
            self.reply = None
        self.reply = chunk if self.reply is None else self.reply + chunk
        written = self.reply.content if isinstance(self.reply.content, list) else [self.reply.content]
        whole = AIMessage(content=[*self.paused, *written], response_metadata=self.reply.response_metadata)
        text = reply_text(whole, partial=True)
        searches = {"searching": web_searching(whole), "searches": web_searches(whole), "sources": web_sources(whole)}
        if not started and text.startswith(self.text) and searches == self.searches:
            if text != self.text:
                self.stream.publish("delta", {"text": text[len(self.text):]})
                self.text = text
            return
        self.text, self.searches = text, searches
        self._whole()

    def answer(self, call: str) -> None:
        if call != self.call:
            self.clear()
            self.call = call
        self.final = True
        self._whole()

    def restart(self) -> None:
        """Discards the current call's reply, for viewers too, because the call is being retried."""
        taken = self.text or self.final or self.searches != NO_SEARCHES
        self.clear()
        if taken:
            self._whole()

    def clear(self) -> None:
        self.call, self.text, self.final, self.searches = "", "", False, NO_SEARCHES
        self.reply: AIMessageChunk | None = None
        self.paused: list = []  # the blocks of a paused reply, before those of the call resuming it

    def snapshot(self) -> dict:
        return {"text": self.text, "final": self.final, **self.searches}

    def _whole(self) -> None:
        self.stream.publish("draft", self.snapshot())


NO_SEARCHES = {"searching": False, "searches": [], "sources": []}


@dataclass(frozen=True)
class View:
    """A viewer's hold on a run in progress."""

    updates: Subscription
    draft: dict | None  # the reply being written (Draft.snapshot), if any
    seen: int  # lines before the updates, which the store already has


class Live:
    """One stream per turn and per task running in this process."""

    def __init__(self):
        self.streams: dict[str, LiveStream] = {}
        self.drafts: dict[str, Draft] = {}

    def open(self, run: str, draft: Draft | None = None) -> None:
        self.streams[run] = stream = LiveStream()
        if draft is not None:
            draft.stream = stream
            self.drafts[run] = draft

    def publish(self, run: str, event: dict) -> None:
        if (stream := self.streams.get(run)) is not None:
            stream.record(event)

    def close(self, run: str) -> None:
        self.drafts.pop(run, None)
        if (stream := self.streams.pop(run, None)) is not None:
            stream.close()

    @contextmanager
    def watch(self, run: str):
        """Subscribes and captures the draft and lines so far without yielding, so the lines before the updates are the
        store's. Yields None if this process isn't running the run."""
        stream = self.streams.get(run)
        if stream is None:
            yield None
            return
        draft = self.drafts.get(run)
        with stream.subscribe() as updates:
            shown = draft.snapshot() if draft is not None else None
            yield View(updates, shown if shown and any(shown.values()) else None, stream.index)
