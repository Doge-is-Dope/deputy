"""Steering messages, read after the current action and before the next model call. Queued and unread messages carry
over to the next run. All access is on the server's event loop, so no lock is needed."""

import asyncio
import time
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field

from computer_use.storage import MAIN
from computer_use.agent.trajectory import Trajectory

# Reader name for task agents. The main agent reads as MAIN.
SUBAGENT = "subagent"


@dataclass
class Message:
    id: str
    text: str
    time: float
    read_by: set[str] = field(default_factory=set)
    queued: bool = False
    computers: tuple[str, ...] = ()  # ids of the saved computers it names


class Inbox:
    """A run's user messages, oldest first, and which agent has read each."""

    def __init__(self):
        self._messages: list[Message] = []
        self.closed = False
        self.log: Trajectory | None = None  # logs each message when first read
        self._arrived = asyncio.Event()

    def put(self, text: str, queued: bool = False, computers: Sequence[str] = ()) -> Message | None:
        """Add a message for this run, or the next if `queued`. None once the run has ended."""
        if self.closed:
            return None
        message = Message(str(uuid.uuid4()), text, time.time(), queued=queued, computers=tuple(computers))
        self._messages.append(message)
        if not queued:
            self._arrived.set()
        return message

    def _steering(self) -> list[Message]:
        return [message for message in self._messages if not message.queued]

    def unread(self, reader: str) -> bool:
        return any(reader not in message.read_by for message in self._steering())

    async def wait(self, reader: str) -> None:
        while not self.unread(reader):
            self._arrived.clear()
            await self._arrived.wait()

    def take(self, reader: str) -> list[Message]:
        """Return and mark the reader's unread messages. The first reader logs each."""
        new = [message for message in self._steering() if reader not in message.read_by]
        for message in new:
            if not message.read_by and self.log is not None:
                self.log.message(message.id, message.text, message.time, message.computers)
            message.read_by.add(reader)
        return new

    def read(self, reader: str) -> list[Message]:
        return [message for message in self._steering() if reader in message.read_by]

    def pending(self) -> list[Message]:
        return [message for message in self._steering() if not message.read_by]

    def queued(self) -> list[Message]:
        return [message for message in self._messages if message.queued]

    def delivered(self) -> list[Message]:
        return [message for message in self._messages if message.read_by]

    def withdraw(self, id: str) -> bool:
        """Remove a message no agent has read yet. False if read or not here."""
        message = next((each for each in self._messages if each.id == id), None)
        if message is None or message.read_by:
            return False
        self._messages.remove(message)
        return True

    def close(self) -> list[Message]:
        """Stop accepting messages; return those the main agent hasn't read, queued ones included, in order."""
        self.closed = True
        return [message for message in self._messages if MAIN not in message.read_by]
