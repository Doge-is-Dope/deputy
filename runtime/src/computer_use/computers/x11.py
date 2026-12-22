"""Controls an X display: a Linux desktop, or the window a remote session is drawn in. Shortcuts, clicks and drags use
xdotool; screenshots, text, streamed input, single wheel notches and pointer reads use a persistent X connection, on
the display's own thread (Worker): a desktop's user can stop its X server, which must not stop the runtime."""

import asyncio
import contextlib
import logging
import os
import queue
import socket
import threading
import time
from asyncio import subprocess
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import Future

from PIL import Image
from Xlib import XK, X
from Xlib import display as xlib
from Xlib.ext import damage

from computer_use.computers import (
    UNREACHABLE, Button, Combo, ComputerClosed, ComputerError, Direction, Frame, Point, Status,
)

BUTTONS = {"left": 1, "middle": 2, "right": 3}
SCROLL_BUTTONS = {"up": 4, "down": 5, "left": 6, "right": 7}

# Key names in `keys` that differ from their X keysym (ctrl, alt, shift, space, letters and digits don't).
KEYSYMS = {
    "win": "super",
    "enter": "Return",
    "esc": "Escape",
    "tab": "Tab",
    "backspace": "BackSpace",
    "delete": "Delete",
    "insert": "Insert",
    "up": "Up",
    "down": "Down",
    "left": "Left",
    "right": "Right",
    "home": "Home",
    "end": "End",
    "pageup": "Prior",
    "pagedown": "Next",
    "/": "slash",
    "\\": "backslash",
    "-": "minus",
    "=": "equal",
    ",": "comma",
    ".": "period",
    ";": "semicolon",
    "'": "apostrophe",
    "`": "grave",
    "[": "bracketleft",
    "]": "bracketright",
}

# Full keysym names for the modifiers; xdotool also takes the short ones.
FULL_KEYSYMS = {"ctrl": "Control_L", "alt": "Alt_L", "shift": "Shift_L", "super": "Super_L"}

# A command running this long has hung; even a 10 s hold_key takes far less.
COMMAND_TIMEOUT_SECONDS = 60
# An X call takes milliseconds (a screenshot about 3 ms, 15 ms on a quarter CPU); a server this late is stopped or paused.
X_TIMEOUT_SECONDS = 3
# Text is typed on key codes bound to its characters. Clients pick up a new keyboard map only a moment later, so a
# sooner press types the old character (in Chromium, xdotool's one-code rebinding typed "繁體" as "繁繁"). So each
# character gets its own code, as many as there are free codes (Xvfb has about ten), pressed once clients catch up. A
# client reads a key's character when handling the press (measured in Firefox), so no code is rebound until the last
# press has had that long too.
REBOUND_SECONDS = 0.1
TYPE_KEY_SECONDS = 0.004  # between a key's press and release, and between keys

logger = logging.getLogger(__name__)


def keysym(key: str, keysyms: Mapping[str, str] = KEYSYMS) -> str:
    if key in keysyms:
        return keysyms[key]
    if key[:1] == "f" and key[1:].isdigit():
        return key.upper()  # "f4" -> "F4"
    return key


def full_keysym(key: str, keysyms: Mapping[str, str] = KEYSYMS) -> str:
    """The full X keysym name, as XTest needs it."""
    name = keysym(key, keysyms)
    return FULL_KEYSYMS.get(name, name)


def xdotool_combo(combo: Combo, keysyms: Mapping[str, str] = KEYSYMS) -> str:
    return "+".join(keysym(key, keysyms) for key in combo)


def held(modifiers: Combo, *actions: str, keysyms: Mapping[str, str] = KEYSYMS) -> list[str]:
    down = [arg for key in modifiers for arg in ("keydown", keysym(key, keysyms))]
    up = [arg for key in reversed(modifiers) for arg in ("keyup", keysym(key, keysyms))]
    return [*down, *actions, *up]


def text_keysym(character: str) -> int:
    code = ord(character)
    if character == "\t":
        return XK.XK_Tab
    return code if 0x20 <= code <= 0x7E or 0xA0 <= code <= 0xFF else 0x01000000 + code


def is_text(sym: int) -> bool:
    """Whether a keysym is a character (as text_keysym gives), not a key such as F1 or BackSpace."""
    return 0x20 <= sym <= 0x7E or 0xA0 <= sym <= 0xFF or sym >= 0x01000000


def moved(point: Point | None, here: Point | None) -> list[str]:
    """xdotool steps that move the pointer, with --sync only if the position changes: on an unchanged one, Debian's
    xdotool 3.20160805 stalls about 15 s on Xvfb (fixed upstream: jordansissel/xdotool#463)."""
    if point is None:
        return []
    return ["mousemove", *(["--sync"] if point != here else []), str(point[0]), str(point[1])]


class NotAnswering(ComputerError):
    """The X server did not answer in time: stopped, or its machine paused. It may answer again later."""

    def __init__(self, display: str):
        super().__init__(f"X display {display} is not answering. Input sent may still arrive once it does: look at the "
                         "screen before doing it again.", UNREACHABLE)


class Worker:
    """A display's own thread for blocking X calls, run in order. A server that stops answering holds up only this
    thread: a call waits at most X_TIMEOUT_SECONDS, and while one is held up, calls to that display from any Computer
    fail at once instead of queueing or starting another thread. A daemon thread, so a held-up call can't keep the
    process from exiting."""

    held_up: dict[str, Future] = {}  # by display: the call running when one timed out, until it returns

    def __init__(self, display: str):
        self.display = display
        self._jobs: queue.SimpleQueue[tuple[Future, Callable] | None] = queue.SimpleQueue()
        self._thread: threading.Thread | None = None
        self._running: Future | None = None

    @property
    def held(self) -> bool:
        return self.display in Worker.held_up

    async def call[T](self, work: Callable[[], T], late: Callable[[T], object] | None = None) -> T:
        """Runs `work` here; `late` gets its result if it comes once the caller stopped waiting. NotAnswering if the
        display is held up."""
        if self.held:
            raise NotAnswering(self.display)
        if self._thread is None:
            self._thread = threading.Thread(target=self._serve, name=f"X {self.display}", daemon=True)
            self._thread.start()
        future: Future[T] = Future()
        self._jobs.put((future, work))
        try:
            return await asyncio.wait_for(asyncio.wrap_future(future), X_TIMEOUT_SECONDS)
        except (TimeoutError, asyncio.CancelledError) as stopped:  # a queued call is cancelled; a running one isn't
            if late:
                future.add_done_callback(lambda done: deliver(done, late))
            if not isinstance(stopped, TimeoutError):
                raise
            if (running := self._running) is not None:
                Worker.held_up[self.display] = running
                running.add_done_callback(lambda _: self._unhold(running))
            raise NotAnswering(self.display) from None

    def _unhold(self, job: Future) -> None:
        if Worker.held_up.get(self.display) is job:
            del Worker.held_up[self.display]

    def stop(self) -> None:
        """Ends the thread after the calls queued, once any held-up call returns."""
        if self._thread is not None:
            self._jobs.put(None)

    def _serve(self) -> None:
        while (job := self._jobs.get()) is not None:
            future, work = job
            if not future.set_running_or_notify_cancel():
                continue
            self._running = future
            try:
                result = work()
            except BaseException as error:
                future.set_exception(error)
            else:
                future.set_result(result)
            finally:
                self._running = None


def deliver[T](done: Future[T], late: Callable[[T], object]) -> None:
    """Hands a call's result to `late`, if it returned one."""
    if not done.cancelled() and done.exception() is None:
        late(done.result())


class ScreenChanges:
    """Counts display changes the X DAMAGE extension reports, on a connection of its own (watch)."""

    def __init__(self, x: xlib.Display, report: int):
        self.count = 0
        self._changed = asyncio.Event()
        self._loop = asyncio.get_running_loop()
        self._x = x
        self._damage = report
        self._closed = False
        try:
            self._fd = self._x.fileno()
            self._loop.add_reader(self._fd, self._on_events)
        except Exception:
            self._x.close()
            raise

    @staticmethod
    def watch(display: str) -> tuple[xlib.Display, int]:
        """A new connection with DAMAGE reporting on, and its report; blocks until the server answers."""
        x = xlib.Display(display)
        try:
            x.damage_query_version()
            report = x.screen().root.damage_create(damage.DamageReportNonEmpty)
            x.flush()
        except Exception:
            x.close()
            raise
        return x, report

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            self._loop.remove_reader(self._fd)
        finally:
            self._changed.set()
            with contextlib.suppress(Exception):  # the display may be gone already
                self._x.close()

    @property
    def closed(self) -> bool:
        return self._closed

    def _on_events(self) -> None:
        try:
            for _ in range(self._x.pending_events()):
                self._x.next_event()
            self._x.damage_subtract(self._damage)  # DAMAGE reports again only once subtracted
            self._x.flush()
        except Exception:  # the display went away; the next call starts watching again
            self.close()
            return
        self.count += 1
        changed, self._changed = self._changed, asyncio.Event()
        changed.set()

    async def after(self, seen: int, timeout: float) -> int:
        if self.count == seen:
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._changed.wait(), timeout)
        return self.count


class X11Computer:
    KEYSYMS: Mapping[str, str] = KEYSYMS

    def __init__(self, display: str):
        self.display = display
        self._env = {**os.environ, "DISPLAY": display}
        self._xtest: xlib.Display | None = None  # the persistent connection (_lasting), used on the worker only
        self._worker = Worker(display)
        self._changes: ScreenChanges | None = None  # created when the live view first asks
        self._no_changes = False  # can't report changes, so every call counts as one
        self._typing = asyncio.Lock()
        self._bound: list[int] = []  # key codes bound to characters, oldest first
        self._pressed = 0.0  # last key press for text
        # Set for good on disconnect: the display may be another desktop's by now, so a live view must not use it.
        self._closed = False

    def _open(self) -> None:
        if self._closed:
            raise ComputerClosed(f"X display {self.display}: this connection was closed")

    async def close(self) -> None:
        self._closed = True
        changes, self._changes = self._changes, None
        display, self._xtest = self._xtest, None
        self._worker.stop()
        try:
            if changes is not None:
                changes.close()
        finally:
            if display is not None:
                with contextlib.suppress(Exception):  # wakes a call held up by a stopped server
                    display.display.socket.shutdown(socket.SHUT_RDWR)
                with contextlib.suppress(Exception):  # the connection may be gone already
                    display.close()

    async def _x[T](self, use: Callable[[xlib.Display], T], failed: str, sends: bool = False) -> T:
        """Runs `use` on the persistent connection, on the worker. ComputerError ("{failed}: ...") if it fails;
        NotAnswering if the server doesn't answer. Input (`sends`) that lands only after its caller gave up may leave
        keys or buttons down, so they are let go of then."""
        self._open()
        try:
            return await self._worker.call(lambda: self._on_display(use), self._let_go if sends else None)
        except ComputerError:
            raise
        except Exception as error:
            raise ComputerError(f"{failed}: {error}") from error

    def _on_display[T](self, use: Callable[[xlib.Display], T]) -> T:
        display = self._lasting()
        try:
            return use(display)
        except ComputerError:
            raise
        except Exception:  # e.g. the display restarted: reconnect on the next call
            self._xtest = None
            with contextlib.suppress(Exception):
                display.close()
            self._open()  # closed under it: python-xlib's own error says nothing useful
            raise

    def _let_go(self, _) -> None:
        with contextlib.suppress(Exception):  # e.g. closed meanwhile
            self._on_display(release_held)

    async def _run(self, *args: str, timeout: float = COMMAND_TIMEOUT_SECONDS) -> None:
        self._open()
        if self._worker.held:  # xdotool would wait for it too
            raise NotAnswering(self.display)
        proc = await asyncio.create_subprocess_exec(
            *args,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            env=self._env,
        )
        try:
            _, err = await asyncio.wait_for(proc.communicate(), timeout)
        except (asyncio.CancelledError, TimeoutError) as stopped:  # don't leave it running
            with contextlib.suppress(ProcessLookupError):
                proc.kill()
            if isinstance(stopped, TimeoutError):
                raise ComputerError(
                    f"{args[0]} did not finish within {timeout:g} seconds and was stopped. It may have done part of "
                    "the action: look at the screen before doing it again."
                ) from None
            raise
        if proc.returncode != 0:
            detail = err.decode(errors="replace").strip() if err else f"exit code {proc.returncode}"
            raise ComputerError(f"{args[0]} failed: {detail}")

    async def status(self) -> Status:
        try:
            await self._x(lambda display: display.screen().root.query_pointer(), "pointer query failed")
        except NotAnswering:  # it may answer again, but waiting is unlikely to help soon
            return Status(False, f"X display {self.display}: not answering", final=True, reason=UNREACHABLE)
        except Exception as error:
            return Status(False, f"X display {self.display}: unreachable ({error})", final=True, reason=UNREACHABLE)
        return Status(True, f"X display {self.display}: connected")

    async def screenshot(self) -> Frame:
        return await asyncio.to_thread(Frame.encode, await self.image())

    async def image(self) -> Image.Image:
        return await self._x(capture, "screenshot failed")

    def _arrive(self, point: Point, here: Point | None) -> list[str]:
        """xdotool steps from `here` to `point`."""
        return moved(point, here)

    def _held(self, modifiers: Combo, *actions: str) -> list[str]:
        return held(modifiers, *actions, keysyms=self.KEYSYMS)

    def _combo(self, combo: Combo) -> str:
        return xdotool_combo(combo, self.KEYSYMS)

    async def click(self, point: Point | None, button: Button, count: int, modifiers: Combo) -> None:
        click = ["click", "--repeat", str(count), "--delay", "50" if count == 1 else "80", str(BUTTONS[button])]
        await self._run("xdotool", *moved(point, await self._here(point)), *self._held(modifiers, *click))

    async def drag(self, path: Sequence[Point], modifiers: Combo) -> None:
        start, *between, end = path
        # Windows starts a drag only once the pointer moves while pressed.
        between = between or [((start[0] + end[0]) // 2, (start[1] + end[1]) // 2)]
        steps, here = ["mousedown", "1", "sleep", "0.1"], start
        for point in between:
            steps += [*moved(point, here), "sleep", "0.1"]
            here = point
        steps += [*self._arrive(end, here), "sleep", "0.1", "mouseup", "1"]
        await self._run("xdotool", *moved(start, await self.cursor_position()), *self._held(modifiers, *steps))

    async def _here(self, point: Point | None) -> Point | None:
        return None if point is None else await self.cursor_position()

    def _lasting(self) -> xlib.Display:
        """The persistent X connection: a call takes a few hundred µs, while xdotool takes several ms to start."""
        self._open()
        if self._xtest is None:
            display = self._xtest = xlib.Display(self.display)
            if self._closed:  # closed while it connected, so close may not have seen it
                self._xtest = None
                with contextlib.suppress(Exception):
                    display.close()
                self._open()
        return self._xtest

    async def _fake_input(self, *events: tuple[int, ...]) -> None:
        """XTest events, each (type, detail) or (type, detail, x, y)."""
        await self._x(lambda display: send(display, *events), "XTest input failed", sends=True)

    async def move(self, point: Point, settle: bool = True) -> None:
        if settle:
            await self._run("xdotool", *self._arrive(point, await self.cursor_position()))
        else:
            await self._fake_input((X.MotionNotify, 0, *point))

    async def mouse_button(self, down: bool, button: Button = "left") -> None:
        await self._fake_input((X.ButtonPress if down else X.ButtonRelease, BUTTONS[button]))

    async def release_all(self) -> None:
        """Releases every key and button down, with XTest events only; a killed xdotool can leave them down."""
        await self._x(release_held, "letting go of keys and buttons failed")

    async def scroll(self, point: Point | None, direction: Direction, amount: int, modifiers: Combo) -> None:
        if amount == 1 and not modifiers:  # a live-view notch; xdotool would wait out its delay
            wheel = SCROLL_BUTTONS[direction]
            moving = [] if point is None else [(X.MotionNotify, 0, *point)]
            await self._fake_input(*moving, (X.ButtonPress, wheel), (X.ButtonRelease, wheel))
            return
        wheel = ["click", "--repeat", str(amount), "--delay", "50", str(SCROLL_BUTTONS[direction])]
        await self._run("xdotool", *moved(point, await self._here(point)), *self._held(modifiers, *wheel))

    async def type_text(self, text: str) -> None:
        async with self._typing:
            for number, line in enumerate(text.replace("\r\n", "\n").split("\n")):
                if number:
                    await self.press([["enter"]])
                while line:
                    await asyncio.sleep(max(0.0, self._pressed + REBOUND_SECONDS - time.monotonic()))
                    syms = [text_keysym(character) for character in line]
                    codes, rebound = await self._x(lambda display: self._bind(display, syms),
                                                   "preparing the keyboard failed")
                    if rebound:
                        await asyncio.sleep(REBOUND_SECONDS)
                    for code in codes:
                        await self._fake_input((X.KeyPress, code))
                        await asyncio.sleep(TYPE_KEY_SECONDS)
                        await self._fake_input((X.KeyRelease, code))
                        await asyncio.sleep(TYPE_KEY_SECONDS)
                    self._pressed = time.monotonic()
                    line = line[len(codes):]

    def _bind(self, display: xlib.Display, keysyms: list[int]) -> tuple[list[int], bool]:
        """Codes for as many keysyms (from the first) as fit, and whether a binding changed. Each gets a code typing it
        unshifted, or a free one (no keysym, or bound earlier by anyone to a character not used here)."""
        first = display.display.info.min_keycode
        mapping = display.get_keyboard_mapping(first, display.display.info.max_keycode - first + 1)
        typing: dict[int, int] = {}  # keysym -> a code that types it unshifted
        held: dict[int, int] = {}  # a free code -> the character it was bound to
        free = []
        for offset, syms in enumerate(mapping):
            code = first + offset
            if not any(syms):
                free.append(code)
            elif syms[0]:
                typing.setdefault(syms[0], code)
                if len(syms) > 1 and syms[1] == syms[0] and is_text(syms[0]):
                    free.append(code)
                    held[code] = syms[0]
        free.sort(key=lambda code: self._bound.index(code) if code in self._bound else -1)  # least recent first
        codes, used, rebound = [], set(), False
        for sym in keysyms:
            if sym not in typing:
                code = next((code for code in free if held.get(code) not in used), None)
                if code is None:
                    break
                free.remove(code)
                if typing.get(held.get(code)) == code:
                    del typing[held[code]]
                display.change_keyboard_mapping(code, [(sym, sym)])
                if code in self._bound:
                    self._bound.remove(code)
                self._bound.append(code)
                typing[sym], held[code], rebound = code, sym, True
            codes.append(typing[sym])
            used.add(sym)
        if not codes:
            raise ComputerError("the keyboard has no free key to type with")
        if rebound:
            display.sync()
        return codes, rebound

    async def press(self, combos: Sequence[Combo]) -> None:
        # Keep the default 12 ms key delay: longer Alt holds can open the task switcher.
        await self._run("xdotool", "key", "--delay", "12", *(self._combo(combo) for combo in combos))

    async def key_state(self, key: str, down: bool) -> None:
        sym = XK.string_to_keysym(full_keysym(key, self.KEYSYMS))

        def on_map(display: xlib.Display) -> bool:
            if code := display.keysym_to_keycode(sym):
                send(display, (X.KeyPress if down else X.KeyRelease, code))
            return bool(code)

        if not await self._x(on_map, "XTest input failed", sends=True):
            # not on the keyboard map: xdotool maps it to a spare key code
            await self._run("xdotool", "keydown" if down else "keyup", keysym(key, self.KEYSYMS))

    async def next_change(self, seen: int, timeout: float) -> int:
        if self._closed:
            await asyncio.sleep(timeout)
            return seen
        if self._no_changes:
            return seen + 1
        if self._changes is None or self._changes.closed:
            watched, self._changes = self._changes is not None, None
            try:
                connection, report = await self._worker.call(lambda: ScreenChanges.watch(self.display),
                                                             late=lambda made: made[0].close())
                changes = ScreenChanges(connection, report)
                if self._closed:  # closed while it connected
                    changes.close()
                    return seen
                self._changes = changes
            except NotAnswering:  # look again next time
                await asyncio.sleep(timeout)
                return seen
            except Exception as error:
                if watched:  # the display went away: look again next time
                    await asyncio.sleep(timeout)
                    return seen
                logger.warning("the display reports no changes (%s); the live view captures at its full rate", error)
                self._no_changes = True
                return seen + 1
        return await self._changes.after(seen, timeout)

    async def hold(self, combo: Combo, seconds: float) -> None:
        keys = self._combo(combo)
        await self._run("xdotool", "keydown", keys, "sleep", str(seconds), "keyup", keys)

    async def cursor_position(self) -> Point:
        pointer = await self._x(lambda display: display.screen().root.query_pointer(), "pointer query failed")
        return pointer.root_x, pointer.root_y


# Blocking X calls, for the worker.

def capture(display: xlib.Display) -> Image.Image:
    root = display.screen().root
    size = root.get_geometry()
    shot = root.get_image(0, 0, size.width, size.height, X.ZPixmap, 0xFFFFFFFF)
    if shot.depth != 24:
        raise ComputerError(f"screenshot failed: unsupported bit depth {shot.depth}")
    return Image.frombytes("RGB", (size.width, size.height), shot.data, "raw", "BGRX", size.width * 4, 1)


def send(display: xlib.Display, *events: tuple[int, ...]) -> None:
    """XTest events, each (type, detail) or (type, detail, x, y), each applied before the next."""
    for event_type, detail, *point in events:
        x, y = point or (0, 0)
        display.xtest_fake_input(event_type, detail, x=x, y=y)
        display.sync()


def release_held(display: xlib.Display) -> None:
    keymap = display.query_keymap()  # one bit per key code
    buttons = display.screen().root.query_pointer().mask
    send(display, *((X.KeyRelease, 8 * index + bit) for index, byte in enumerate(keymap) for bit in range(8)
                    if byte >> bit & 1))
    send(display, *((X.ButtonRelease, button) for button, mask in ((1, X.Button1Mask), (2, X.Button2Mask),
                                                                    (3, X.Button3Mask)) if buttons & mask))
