"""Commands run on the Windows machine by its optional Windows Tools host; without it the agent has only the screen,
mouse and keyboard."""

from typing import Protocol


class HostError(Exception):
    """A call refused or never answered. `sent` is False if it certainly never ran; else it may have, so no resend."""

    def __init__(self, code: str, message: str, *, sent: bool = True):
        super().__init__(message)
        self.code, self.sent = code, sent


class Channel(Protocol):
    """How calls reach the host. `target` is the session and lease a call is for; the host refuses other targets'."""

    async def call(self, method: str, target: dict | None = None, args: dict | None = None, *, timeout: float = 5) -> dict: ...

    async def call_tool(self, name: str, target: dict | None, args: dict, *, timeout: float) -> dict: ...  # raw result

    async def tools(self, *, timeout: float = 5) -> list[dict]: ...  # as MCP describes them

    # Places a file for the lease's target unless one of its name is there; returns its full path on the computer.
    async def put_file(self, target: dict, folder: str, name: str, data: bytes, *, timeout: float) -> str: ...

    # A file's bytes, at most `limit` + 1 of them, so a longer one shows as too long without being read whole.
    async def get_file(self, target: dict, folder: str, name: str, *, limit: int, timeout: float) -> bytes: ...

    # Makes the folder files are put in and taken from if it is missing; returns its full path on the computer.
    async def make_folder(self, target: dict, folder: str, *, timeout: float) -> str: ...
