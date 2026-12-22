"""Desktop backend contract: lossless screenshots and input, with desktop.keys names mapped to the backend's codes.
Backends connect lazily, reconnect without replaying input or changing control, and belong to one server. Executor
applies the agent's input rules; desktop.webrtc handles the user's input."""

import io
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal, Protocol

from PIL import Image


Point = tuple[int, int]
Button = Literal["left", "middle", "right"]
Direction = Literal["up", "down", "left", "right"]
Combo = Sequence[str]  # keys pressed together, e.g. ["ctrl", "s"]
OS = Literal["windows", "linux"]  # the desktop's OS, which picks the wording and skills its agent gets

# Why a computer is not connected, or was not saved or started: codes the page words in its own language (Status.reason,
# ComputerError.reason, the API's "reason"). The English text beside them stays, for the agent and the raw error.
UNREACHABLE = "unreachable"
SIGN_IN_REFUSED = "sign_in_refused"
CERTIFICATE_CHANGED = "certificate_changed"
NO_PASSWORD = "no_password"  # none saved, and each try would count toward a lockout
NO_SECRET_KEY = "no_secret_key"  # CU_SECRET_KEY is not set, or is not the one its secrets were sealed with
NAME_TAKEN = "name_taken"
LAUNCHER_OFF = "launcher_off"  # this runtime starts no local computers
# Making or starting a local computer.
USER_LIMIT = "user_limit"
HOST_FULL = "host_full"  # short of memory or disk for another desktop
START_FAILED = "start_failed"


class Refused(ValueError):
    """A request turned down for a reason the page words (one of the codes above)."""

    def __init__(self, message: str, reason: str):
        super().__init__(message)
        self.reason = reason


class ComputerError(RuntimeError):
    """Input or a screenshot could not be delivered, or the computer could not connect (`reason`, if known)."""

    failure_code = "E-DESKTOP"  # agent.failures

    def __init__(self, message: str = "", reason: str = ""):
        super().__init__(message)
        self.reason = reason


class ComputerClosed(ComputerError):
    """The connection closed for good because the desktop was disconnected; holders need a new one."""


@dataclass(frozen=True)
class Frame:
    """One lossless screenshot. Coordinates in actions are pixels of the screen it shows."""

    png: bytes
    width: int
    height: int

    @classmethod
    def of(cls, png: bytes) -> "Frame":
        with Image.open(io.BytesIO(png)) as image:
            return cls(png, image.width, image.height)

    @classmethod
    def encode(cls, image: Image.Image) -> "Frame":
        buffer = io.BytesIO()
        image.save(buffer, format="PNG")
        return cls(buffer.getvalue(), image.width, image.height)


@dataclass(frozen=True)
class Status:
    connected: bool
    detail: str = ""  # shown to the model with every screenshot, e.g. "RDP session: connected"
    final: bool = False  # waiting won't fix it soon, so report it now
    reason: str = ""  # one of the codes above, when known


class Computer(Protocol):
    # Closes this server's connections once callers stopped, leaving the session running. Safe to repeat or after a
    # partial start; sends no input.
    async def close(self) -> None: ...
    async def status(self) -> Status: ...
    async def screenshot(self) -> Frame: ...
    async def image(self) -> Image.Image: ...  # cheaper than encoding a PNG
    # A point of None means "where the pointer already is"; modifiers are held during the action.
    async def click(self, point: Point | None, button: Button, count: int, modifiers: Combo) -> None: ...
    async def drag(self, path: Sequence[Point], modifiers: Combo) -> None: ...
    # A person's pointer moves come in a stream, so they need no settling; the agent's single moves do.
    async def move(self, point: Point, settle: bool = True) -> None: ...
    async def mouse_button(self, down: bool, button: Button = "left") -> None: ...
    async def scroll(self, point: Point | None, direction: Direction, amount: int, modifiers: Combo) -> None: ...
    async def type_text(self, text: str) -> None: ...  # a newline presses Enter
    async def press(self, combos: Sequence[Combo]) -> None: ...
    async def hold(self, combo: Combo, seconds: float) -> None: ...
    async def key_state(self, key: str, down: bool) -> None: ...  # one key down or up, for a person's typing
    # Releases every key and button still down, and only those: after input stopped partway, or at a handover.
    async def release_all(self) -> None: ...
    # Waits until the screen may have changed since `seen` (0, or the last return), or `timeout` seconds. Lets the live
    # view capture right after a change.
    async def next_change(self, seen: int, timeout: float) -> int: ...
    async def cursor_position(self) -> Point: ...
