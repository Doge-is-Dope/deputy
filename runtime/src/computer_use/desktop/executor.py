"""Every agent action goes through here. Input needs agent control, a connected desktop and a screen matching the last
observation; it returns a settled screenshot, and interrupted input releases held keys and buttons. The control lock
keeps a takeover from racing a dispatch."""

import asyncio
import json
import time
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, replace
from functools import partial

from PIL import Image

from computer_use.computers import Combo, Computer, ComputerError, Frame, Point
from computer_use.events import ActionReason
from computer_use.desktop.actions import BATCHABLE, CLICKS
from computer_use.desktop.control import Control, ControlState, let_go
from computer_use.desktop.judge import ScreenJudge
from computer_use.desktop.keys import blocked_combo, parse_combos, parse_modifiers
from computer_use.desktop.screen import NOISE, Shot, capture, describe, diff, gray, lasting_diff, settle, settle_judged

# Wait after an action for a change that may never come (screen.settle); some keys use less (_key).
SETTLE_SECONDS = 1.5
# Unchanged input prompts replanning; only repeated identical actions stop the task.
REPLAN_UNCHANGED = 3
STOP_REPEATS = 6
# Watch a changed screen this long to tell what keeps moving (marching ants, a spinner) from a change that stays.
MOVING_WATCH_SECONDS = 0.25
# rdp-session.sh reconnects RDP in 8-27 s usually, 97 s at most seen (2026-11-06); past the limit the task stops.
RECONNECT_POLL_SECONDS = 1.0
RECONNECT_LIMIT_SECONDS = 120
# The session window shows black and sign-in screens for 1.3-1.6 s before the desktop (2026-11-06); a sign-in screen
# looks still, so settling isn't enough.
RECONNECT_SIGN_IN_SECONDS = 3.0
# For keys, the screen counts as changed only if a menu or dialog may have taken focus. At 1280x800 over RDP
# (2026-10-06) the smallest such change (the taskbar's two-item menu) is 2301 pixels; the taskbar's redraw about a
# second after a window switch is 68-249.
FOCUS_CHANGE = 1000
# Games read keys once a frame and miss a 12 ms tap.
PRESS_HOLD_SECONDS = 0.2
# Times press_while waits out a screen still moving after a press (each up to screen.settle's cap).
PRESS_ANIMATION_WAITS = 3


@dataclass(frozen=True)
class ActionResult:
    ok: bool
    text: str
    frame: Frame | None = None
    changed: bool | None = None  # for input meant to change the screen, whether it did
    reason: ActionReason | None = None  # a deliberate refusal, unlike input that failed or may have arrived
    judged: bool | None = None  # the judge's verdict on the returned screen (press_while)


class Rejected(Exception):
    """Not sent: a point off the screen, an unknown key, or input the agent may not send."""


class Disconnected(Exception):
    """The desktop did not reconnect within RECONNECT_LIMIT_SECONDS."""

    def __init__(self, seconds: float):
        self.seconds = seconds
        super().__init__(f"the desktop did not reconnect within {seconds:g} seconds")


class Executor:
    def __init__(self, computer: Computer, control: Control, judge: ScreenJudge | None = None):
        self.computer = computer
        self.control = control
        self.judge = judge
        # The screen last given to the model, or a batch step's for the next step; its PNG is made on demand.
        self._shown: Frame | Image.Image | None = None
        self._seen: Image.Image | None = None  # in gray, to compare later screens with
        self.shown_at: float | None = None  # on the clock Control's `since` uses
        self.unchanged = 0  # input actions in a row that left it unchanged
        self.repeats = 0  # of those, how many in a row were the same as the latest
        self._last_unchanged: str | None = None  # as JSON
        self.approved = False  # the next action was approved on its screen (middleware.approvals)
        self.unshown = False  # a call changed the screen without showing it; the next model call gets it first
        self.passing = False  # a non-final batch step runs; its screen goes to the next step, not the model
        self._actions: dict[str, Callable[..., Awaitable[ActionResult]]] = {
            "screenshot": self._screenshot,
            "zoom": self._zoom,
            **{name: partial(self._click, name) for name in CLICKS},
            "left_click_drag": self._drag,
            "mouse_move": self._move,
            "left_mouse_down": partial(self._mouse_button, True),
            "left_mouse_up": partial(self._mouse_button, False),
            "cursor_position": self._cursor_position,
            "scroll": self._scroll,
            "type": self._type,
            "key": self._key,
            "hold_key": self._hold_key,
            "wait": self._wait,
            "press_while": self._press_while,
        }

    @property
    def stuck(self) -> bool:
        return self.repeats >= STOP_REPEATS

    def clear_unchanged(self) -> None:
        """Resets the counts after the screen changed some other way, e.g. by the user."""
        self.unchanged, self.repeats, self._last_unchanged = 0, 0, None

    async def shown(self) -> Frame | None:
        """What the next action is checked against: the screen last given to the model, or a batch step's."""
        if isinstance(self._shown, Image.Image):
            self._shown = await asyncio.to_thread(Frame.encode, self._shown)
        return self._shown

    async def observe(self, note: str, shot: Shot | None = None) -> ActionResult:
        """A note and the screen (captured unless given) for the model's next decision."""
        image, self._seen = shot or await capture(self.computer)
        frame = await asyncio.to_thread(Frame.encode, image)
        self._shown, self.shown_at, self.unshown = frame, time.time(), False
        return ActionResult(True, describe(note, frame, await self.computer.status()), frame)

    async def _done(self, note: str, shot: Shot | None = None) -> ActionResult:
        """What an action did, with the screen it left; while `passing` the screen is only kept for the next step."""
        if not self.passing:
            return await self.observe(note, shot)
        self._shown, self._seen = shot or await capture(self.computer)
        self.shown_at, self.unshown = time.time(), False
        return ActionResult(True, note)

    async def settled(self, seconds: float) -> Shot:
        """The screen once any change has drawn, waiting at most `seconds` if nothing changes."""
        if self._seen is None:
            return await capture(self.computer)
        return await settle(self.computer, self._seen, seconds)

    async def wait_for_connection(self) -> float | None:
        """Blocks until the desktop is back and drawn (the backend reconnects on its own). Returns how long it was
        gone, or None; Disconnected if not back within RECONNECT_LIMIT_SECONDS."""
        if (await self.computer.status()).connected:
            return None
        started = time.monotonic()
        while not (await self.computer.status()).connected:
            if time.monotonic() - started >= RECONNECT_LIMIT_SECONDS:
                raise Disconnected(RECONNECT_LIMIT_SECONDS)
            await asyncio.sleep(RECONNECT_POLL_SECONDS)
        gone = time.monotonic() - started
        await asyncio.sleep(RECONNECT_SIGN_IN_SECONDS)
        return gone

    def approve_next(self) -> None:
        self.approved = True

    async def run(self, name: str, args: dict, *, in_batch: bool = False) -> ActionResult:
        try:
            return await self._run(name, args, in_batch=in_batch)
        finally:  # an approval covers only the one action it was given for
            self.approved = self.passing = False

    async def held(self) -> ActionResult | None:
        """The result saying why the agent may not act now, or None if it may."""
        control = self.control.read()
        if blocked := self._control_blocked(control):
            return blocked
        if not (await self.computer.status()).connected:
            # Input would reach no desktop, and a screenshot would show none.
            return ActionResult(False, "Not executed: the desktop is disconnected.", reason="disconnected")
        return await self._held_back(control)

    async def _run(self, name: str, args: dict, *, in_batch: bool = False) -> ActionResult:
        action = self._actions.get(name)
        if action is None:
            return ActionResult(False, f"Unknown action {name!r}")
        if held := await self.held():
            return held
        try:
            action_args = {**args, "no_change_seconds": None} if in_batch and name == "key" else args
            result = await action(**action_args)
        except Rejected as error:
            return ActionResult(False, str(error))
        except ComputerError as error:
            return await self._failed(str(error))
        return self._count_unchanged(name, args, result)

    async def _failed(self, reason: str) -> ActionResult:
        """For input that failed or may not have arrived: the reason, and the current screen if it can be captured."""
        try:
            return replace(await self.observe(reason), ok=False)
        except ComputerError:
            return ActionResult(False, reason)

    async def run_batch(self, steps: Sequence[tuple[str, dict]]) -> ActionResult:
        """Runs actions decided from one screenshot (BATCHABLE) in order, each once the last has settled and only if
        the screen still looks as it did. The first failed or held-back action stops the rest."""
        if not steps:
            return ActionResult(False, "Nothing was sent: the batch has no actions.")
        if others := [name for name, _ in steps if name not in BATCHABLE]:
            return ActionResult(False, f"Nothing was sent: {', '.join(others)} cannot be part of a batch.")
        done: list[str] = []
        for number, (name, args) in enumerate(steps, 1):
            self.passing = number < len(steps)
            result = await self.run(name, args, in_batch=True)
            if not result.ok:
                return _stopped(done, result, len(steps))
            done.append(result.text)
        *earlier, last = done
        return replace(result, text="\n".join(_numbered([*map(_first_line, earlier), last])))

    def _count_unchanged(self, name: str, args: dict, result: ActionResult) -> ActionResult:
        """Counts unchanged input in a row and repeats of one action; from REPLAN_UNCHANGED on, asks for another way."""
        if result.changed is None:
            return result
        if result.changed:
            self.clear_unchanged()
            return result
        action = json.dumps([name, args], sort_keys=True)
        self.repeats = self.repeats + 1 if action == self._last_unchanged else 1
        self.unchanged, self._last_unchanged = self.unchanged + 1, action
        if self.unchanged < REPLAN_UNCHANGED:
            return result
        replan = (
            f"Your last {self.unchanged} actions did not change the screen. Do not repeat them: look at the screen "
            "again and try another way (a different control or a keyboard shortcut), or stop and say what blocks you."
        )
        return replace(result, text=f"{result.text}\n{replan}")

    async def _send(
        self, send: Callable[[], Awaitable[None]], note: str, points: Sequence[Point] = (), expect_change: bool = True,
        *, no_change_seconds: float | None = None, condition: str | None = None, judged_now: bool = False,
    ) -> ActionResult:
        """Sends input if the screen still looks as the model saw it (around `points`, or anywhere for keys), or if
        `judged_now` found the condition on the current screen. Returns the screen once still."""
        seen, now = self._seen, await gray(self.computer)
        if seen is not None and not judged_now and await self._stale(seen, now, points):
            # An app that loaded while the model decided can put something else under the click or before the keys.
            self.clear_unchanged()
            stale = "Not executed: the screen changed since your last screenshot. This is the current screen; decide again."
            return replace(await self.observe(stale), ok=False, reason="screenChanged")
        # A takeover during the screen check holds this input back; one from now on waits until it is sent.
        async with self.control.locked() as control:
            if held_back := await self._held_back(control):
                return held_back
            try:
                await send()
            except (asyncio.CancelledError, Exception):
                # Stopped partway, e.g. mid-drag: release whatever is still down.
                await let_go(self.computer)
                raise
        wait = SETTLE_SECONDS if no_change_seconds is None else min(no_change_seconds, SETTLE_SECONDS)
        judged = None
        if self.judge and condition:  # press_while: judge the screen while it settles
            shot, judged = await settle_judged(self.computer, now, wait, partial(self.judge.holds, condition=condition))
        else:
            shot = await settle(self.computer, now, wait)
        if not expect_change:
            return await self._done(note, shot)
        after = shot[1]
        if await diff(now, after) < NOISE:
            # Windows panels can take seconds to open; without this the model repeats toggles like "win".
            note += (" The screen has not changed yet. If you expected it to change, it may still be loading: look again "
                     "before you repeat it.")
        result = replace(await self._done(note, shot), judged=judged)
        return result if seen is None else replace(result, changed=await diff(seen, after) >= NOISE)

    def _control_blocked(self, control: ControlState) -> ActionResult | None:
        if control.allows_input("agent"):
            return None
        return ActionResult(False, "Not executed: the user has control of the desktop.", reason="userControl")

    async def _held_back(self, control: ControlState) -> ActionResult | None:
        """The result saying why no input may be sent now (with the screen, if any), or None."""
        if blocked := self._control_blocked(control):
            return blocked
        if self.shown_at is not None and control.since > self.shown_at:
            # The user took over and back while the model decided; _send's check compares only around a click.
            self.clear_unchanged()
            note = "Not executed: the user had control after your last screenshot. This is the current screen; decide again."
            return replace(await self.observe(note), ok=False, reason="userActed")
        return None

    async def _stale(self, seen: Image.Image, now: Image.Image, points: Sequence[Point]) -> bool:
        """Whether the screen moved on near the targets, or for keys enough to move focus, ignoring ongoing motion."""
        if not points and self.approved:
            # Approval waits can change taskbar widgets or tooltips without moving focus. Pointers are still checked.
            return False
        least = NOISE if points else FOCUS_CHANGE
        if await diff(seen, now, points) < least:
            return False
        await asyncio.sleep(MOVING_WATCH_SECONDS)
        if await lasting_diff(seen, now, await gray(self.computer), points) < least:
            return False
        if points or self.judge is None or (shown := await self.shown()) is None:
            return True
        # A window animating on its own (a game's title, text printing) moves more than a menu, yet is the same screen.
        return not await self.judge.same_screen(shown.png, (await self.computer.screenshot()).png)

    async def _target(self, point: Point | None) -> list[Point]:
        return [point if point is not None else await self.computer.cursor_position()]

    async def _point(self, coordinate: Sequence[int] | None) -> Point | None:
        if coordinate is None:
            return None
        screen = self._shown or await self.computer.image()
        x, y = coordinate
        if not (0 <= x < screen.width and 0 <= y < screen.height):
            raise Rejected(f"({x}, {y}) is outside the {screen.width}x{screen.height} screen")
        return x, y

    async def _screenshot(self) -> ActionResult:
        return await self.observe("Current screen.")

    async def _zoom(self, region: Sequence[int]) -> ActionResult:
        screen = await self.computer.image()
        x0, y0, x1, y1 = region
        if not (0 <= x0 < x1 <= screen.width and 0 <= y0 < y1 <= screen.height):
            raise Rejected(f"{region} is not a region inside the {screen.width}x{screen.height} screen")
        # An enlarged crop, not the screen: it does not change what the model has seen.
        crop, scale = await asyncio.to_thread(_enlarged, screen, (x0, y0, x1, y1))
        return ActionResult(True, f"Region ({x0}, {y0})-({x1}, {y1}) enlarged {scale:.1f}x.", crop)

    async def _click(self, name: str, coordinate: Sequence[int] | None = None, text: str | None = None) -> ActionResult:
        button, count, what = CLICKS[name]
        point, modifiers = await self._point(coordinate), _modifiers(text)
        note = f"{what} {_at(point)}{_holding(modifiers)}."
        click = partial(self.computer.click, point, button, count, modifiers)
        return await self._send(click, note, await self._target(point))

    async def _drag(
        self, start_coordinate: Sequence[int], coordinate: Sequence[int], text: str | None = None
    ) -> ActionResult:
        start, end, modifiers = await self._point(start_coordinate), await self._point(coordinate), _modifiers(text)
        note = f"Dragged from {start} to {end}{_holding(modifiers)}."
        return await self._send(lambda: self.computer.drag([start, end], modifiers), note, [start, end])

    async def _move(self, coordinate: Sequence[int]) -> ActionResult:
        point = await self._point(coordinate)
        note = f"Moved the pointer to {point}."
        return await self._send(lambda: self.computer.move(point), note, [point], expect_change=False)

    async def _mouse_button(self, down: bool) -> ActionResult:
        note = "Left button pressed." if down else "Left button released."
        press = partial(self.computer.mouse_button, down)
        return await self._send(press, note, await self._target(None), expect_change=not down)

    async def _cursor_position(self) -> ActionResult:
        x, y = await self.computer.cursor_position()
        return ActionResult(True, f"The pointer is at ({x}, {y}).")

    async def _scroll(
        self, scroll_direction: str, scroll_amount: int = 3, coordinate: Sequence[int] | None = None, text: str | None = None
    ) -> ActionResult:
        point, modifiers = await self._point(coordinate), _modifiers(text)
        note = f"Scrolled {scroll_direction} {scroll_amount} {_at(point)}{_holding(modifiers)}."
        scroll = partial(self.computer.scroll, point, scroll_direction, scroll_amount, modifiers)
        return await self._send(scroll, note, await self._target(point))

    async def _type(self, text: str) -> ActionResult:
        return await self._send(lambda: self.computer.type_text(text), f"Typed {len(text)} characters.")

    async def _key(self, text: str, repeat: int = 1, no_change_seconds: float | None = 0.8) -> ActionResult:
        sequence = _combos(text) * repeat
        note = f"Pressed {' '.join('+'.join(combo) for combo in sequence)}."
        # Only these single shortcuts get the shorter no-change wait; drawing keeps the usual quiet wait.
        if repeat != 1 or sequence not in ([["home"]], [["end"]], [["ctrl", "a"]]):
            no_change_seconds = None
        return await self._send(lambda: self.computer.press(sequence), note, no_change_seconds=no_change_seconds)

    async def _hold_key(self, text: str, duration: float) -> ActionResult:
        combos = _combos(text)
        if len(combos) != 1:
            raise Rejected("Hold one key or combo at a time")
        combo = combos[0]
        note = f"Held {'+'.join(combo)} for {duration:g} seconds."
        return await self._send(lambda: self.computer.hold(combo, duration), note)

    async def _press_while(self, text: str, condition: str, max_presses: int = 20) -> ActionResult:
        """Presses a key repeatedly while the judge finds the condition on the screen, checking before each press."""
        combos = _combos(text)
        if self.judge is None:
            raise Rejected("press_while needs a screen judge, and none is set up")
        if len(combos) != 1:
            raise Rejected("Press one key or combo at a time")
        combo, pressed, waits, result = combos[0], 0, 0, None
        key = '+'.join(combo)
        why = f"it reached {max_presses} presses"
        while pressed < max_presses:
            first = result is None
            if result and result.judged is not None:
                held = result.judged  # judged while the screen settled after the last press
            else:
                # Before the first press, judge the current screen: text kept printing while the model decided.
                shown = await self.computer.screenshot() if first else result.frame
                held = await self.judge.holds(shown.png, condition)
            if not held:
                why = "the condition no longer held"
                break
            press = partial(self.computer.hold, combo, PRESS_HOLD_SECONDS)
            sent = await self._send(press, f"Held {key}.", condition=condition, judged_now=first)
            if not sent.ok and not (pressed and sent.reason == "screenChanged"):
                return sent
            if not sent.ok:  # still moving after the last press (an animation): wait, then judge
                waits += 1
                if waits > PRESS_ANIMATION_WAITS:
                    result, why = sent, "the screen kept changing after the last press"
                    break
                result = await self.observe(f"Held {key}.", await settle(self.computer, await gray(self.computer), 0))
                continue
            result = sent
            pressed += 1
            if result.changed is False or "has not changed yet" in result.text:
                why = "the last press left the screen unchanged"
                break
        note = f"Pressed {key} {pressed} times; stopped because {why}."
        if result is None:
            return await self.observe(note)
        # A last press refused because the screen kept moving does not undo the presses before it.
        return replace(result, ok=True, reason=None, text=describe(note, result.frame, await self.computer.status()))

    async def _wait(self, duration: float = 2.0) -> ActionResult:
        await asyncio.sleep(duration)
        return await self._done(f"Waited {duration:g} seconds.")



def _modifiers(text: str | None) -> list[str]:
    try:
        return parse_modifiers(text)
    except ValueError as error:
        raise Rejected(str(error)) from error


def _combos(text: str) -> list[list[str]]:
    try:
        combos = parse_combos(text)
    except ValueError as error:
        raise Rejected(str(error)) from error
    if reason := blocked_combo(combos):
        raise Rejected(f"Not allowed: {reason}")
    return combos


def _stopped(done: list[str], failed: ActionResult, total: int) -> ActionResult:
    """A batch stopped at a failed or held-back action: the reason, what was sent and left out, and any screen."""
    reason, _, screen = failed.text.partition("\n")
    number = len(done) + 1
    lines = [f"Stopped at action {number} of {total}: {reason}" if done else reason]
    lines += _numbered(map(_first_line, done))
    if number + 1 == total:
        lines.append(f"Action {total} was not sent.")
    elif number < total:
        lines.append(f"Actions {number + 1} to {total} were not sent.")
    # Earlier actions already reached the desktop, so the batch as a whole wasn't held back.
    return replace(failed, text="\n".join([*lines, screen] if screen else lines), reason=failed.reason if not done else None)


def _first_line(text: str) -> str:
    return text.split("\n", 1)[0]


def _numbered(lines) -> list[str]:
    return [f"{number}. {line}" for number, line in enumerate(lines, 1)]


def _at(point: Point | None) -> str:
    return "at the pointer" if point is None else f"at ({point[0]}, {point[1]})"


def _holding(modifiers: Combo) -> str:
    return f" holding {'+'.join(modifiers)}" if modifiers else ""


def _enlarged(screen: Image.Image, box: tuple[int, int, int, int]) -> tuple[Frame, float]:
    """The region enlarged as far as it fits the screen, and by how much."""
    image = screen.crop(box)
    scale = max(1.0, min(screen.width / image.width, screen.height / image.height))
    image = image.resize((round(image.width * scale), round(image.height * scale)), Image.Resampling.LANCZOS)
    return Frame.encode(image), scale
