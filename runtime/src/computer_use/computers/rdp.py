"""Controls a Windows RDP session that FreeRDP draws in a window on an X display. Text goes through FreeRDP's Unicode
pipe; other input through the X display (X11Computer)."""

import asyncio
import contextlib
import fcntl
import os
import stat
import termios
import time
from array import array
from pathlib import Path

from Xlib import XK, X

from computer_use.computers import CERTIFICATE_CHANGED, SIGN_IN_REFUSED, UNREACHABLE, ComputerError, Point, Status
from computer_use.computers.x11 import KEYSYMS as X11_KEYSYMS, NotAnswering, X11Computer, moved

XK.load_keysym_group("xkb")  # ISO_Left_Tab, for Tab (KEYSYMS)

SESSION_CLASS = "rdp-session"  # the WM_CLASS rdp-session.sh gives xfreerdp's window
# FreeRDP's error when the computer's certificate is not the one first trusted.
CERTIFICATE_ERROR = "ERRCONNECT_TLS_CONNECT_FAILED"

# Text-free keysyms rdp-session.sh maps to these keys; otherwise FreeRDP sends Escape, Tab and Delete as characters.
KEYSYMS = {**X11_KEYSYMS, "esc": "Cancel", "tab": "ISO_Left_Tab", "delete": "Select"}

TEXT_TIMEOUT_SECONDS = 3
# FreeRDP reads the text pipe 63 bytes at a time; 15 characters never take more.
TEXT_CHUNK_CHARACTERS = 15
# FreeRDP sends a press and release per UTF-16 unit, 5 ms apart. Faster garbles text: Windows queues only 100 key
# events, and when more arrive at once, later characters replace earlier ones.
TEXT_KEY_EVENT_SECONDS = 0.005


def settled(point: Point, here: Point | None) -> list[str]:
    """Moves to `point` and nudges a pixel aside and back: over RDP, Windows applies a move only when the next one
    arrives (measured with a drag selection box)."""
    x, y = point
    aside = (x - 1 if x > 0 else x + 1, y)
    return [*moved(point, here), "sleep", "0.05", *moved(aside, point), "sleep", "0.05", *moved(point, aside)]


def shows_session(window) -> bool:
    """Whether a viewable window under `window` is the session's, which xfreerdp maps only once the session is up.
    Windows that aren't viewable are skipped, since nothing under them is."""
    for child in window.query_tree().children:
        if child.get_attributes().map_state != X.IsViewable:
            continue
        if (child.get_wm_class() or ("", ""))[1] == SESSION_CLASS or shows_session(child):
            return True
    return False


class RdpComputer(X11Computer):
    KEYSYMS = KEYSYMS

    def __init__(self, display: str, keyboard_pipe: Path = Path("/tmp/rdp-keyboard")):
        super().__init__(display)
        self.keyboard_pipe = keyboard_pipe

    def _arrive(self, point: Point, here: Point | None) -> list[str]:
        return settled(point, here)

    async def status(self) -> Status:
        # rdp-session.sh stops reconnecting after a refused sign-in and leaves FreeRDP's error here.
        with contextlib.suppress(OSError):
            error = self.keyboard_pipe.with_name("rdp-signin-failed").read_text().strip()
            return Status(False, f"RDP session: SIGN-IN FAILED ({error}), not retrying: check the computer's user "
                          "and password, then connect it again", final=True, reason=SIGN_IN_REFUSED)
        try:
            up = await self._x(lambda display: shows_session(display.screen().root), "reading the windows failed")
        except NotAnswering:  # it may answer again, but waiting is unlikely to help soon
            return Status(False, "RDP session: DISCONNECTED (its display is not answering)", final=True,
                          reason=UNREACHABLE)
        except Exception as error:  # e.g. the display restarted; reconnect on the next call
            return Status(False, f"RDP session: DISCONNECTED ({error})")
        if up:
            return Status(True, "RDP session: connected")
        # The last attempt failed (off, asleep, wrong address, changed certificate); rdp-session.sh retries every 5 s.
        with contextlib.suppress(OSError):
            error = self.keyboard_pipe.with_name("rdp-unreached").read_text().strip()
            return Status(False, f"RDP session: DISCONNECTED ({error}): could not connect; retrying", final=True,
                          reason=CERTIFICATE_CHANGED if error == CERTIFICATE_ERROR else UNREACHABLE)
        return Status(False, "RDP session: DISCONNECTED (no window)")

    async def type_text(self, text: str) -> None:
        async with self._typing:
            for number, line in enumerate(text.replace("\r\n", "\n").split("\n")):
                if number:
                    await self.press([["enter"]])
                chunk = ""
                for start in range(0, len(line), TEXT_CHUNK_CHARACTERS):
                    chunk = line[start:start + TEXT_CHUNK_CHARACTERS]
                    await self._unicode_chunk(chunk)
                # Let FreeRDP type the last chunk before Enter or the next action.
                await asyncio.sleep(0.05 + len(chunk.encode("utf-16-le")) * TEXT_KEY_EVENT_SECONDS)

    async def _unicode_chunk(self, text: str) -> None:
        # Return once FreeRDP has read it, which it does after typing the previous chunk.
        reader = None
        try:
            if not stat.S_ISFIFO(os.stat(self.keyboard_pipe).st_mode):
                raise ComputerError("The RDP text input path is not a pipe; nothing was sent.")
            # Open and write back to back: FreeRDP stops reading the pipe for good if it finds a writer but no text.
            writer = os.open(self.keyboard_pipe, os.O_WRONLY | os.O_NONBLOCK)
            try:
                payload = text.encode("utf-8")
                if os.write(writer, payload) != len(payload):
                    raise ComputerError("The RDP text transfer was partial; check the screen before retrying.")
            finally:
                os.close(writer)
            reader = os.open(self.keyboard_pipe, os.O_RDONLY | os.O_NONBLOCK)
            due = time.monotonic() + TEXT_TIMEOUT_SECONDS
            while True:
                pending = array("i", [0])
                fcntl.ioctl(reader, termios.FIONREAD, pending, True)
                if not pending[0]:
                    break
                if time.monotonic() >= due:
                    raise ComputerError("RDP did not take the text; check the connection before retrying.")
                await asyncio.sleep(0.002)
        except OSError as error:
            raise ComputerError("The RDP text input pipe is unavailable; check the desktop connection.") from error
        finally:
            if reader is not None:
                os.close(reader)

