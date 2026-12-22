"""Screenshot descriptions, change detection, settling and approval target marks."""

import asyncio
import io
from collections.abc import Awaitable, Callable, Sequence

from PIL import Image, ImageChops, ImageDraw, ImageFilter

from computer_use.computers import Computer, Frame, Point, Status

# A pixel changed when its gray level moves by more than this. RDP is lossless here, so only drawing changes it.
PIXEL_DELTA = 32
# Fewer changed pixels is noise. At 1280x800 over RDP (2026-10-06) the taskbar clock's minute is 28-39 and a still
# screen 0; the smallest real effects were 69 (Paint's status bar after ctrl+s) and 104-123 (a digit or "enter" in
# Notepad).
NOISE = 50
# Half-size of the patch checked around a pointer target. Under 14 high: hover tooltips start 14 pixels below the point
# (measured over RDP on Excel and Explorer).
PATCH = (30, 12)
# A pixel this close to one that moved counts as moving: marching ants toggle pixels spread along a line.
MOVING_MARGIN = 4
# After drawing, wait for SETTLE_QUIET_SECONDS of stillness, up to SETTLE_MAX_SECONDS in all. If nothing draws, the
# executor sets the wait (executor.SETTLE_SECONDS).
SETTLE_QUIET_SECONDS = 0.5
SETTLE_MAX_SECONDS = 3.0
SETTLE_POLL_SECONDS = 0.1
# Settling watches CELL x CELL cells. One that returns to an earlier look is animating on its own: a blinking cursor,
# or a flashing taskbar button (two exact looks, 0.53 s apart, over RDP 2026-11-07). Otherwise such a screen is never
# still and every action waits SETTLE_MAX_SECONDS.
CELL = 32
# How long settle_judged waits for a judge call still running after settling.
JUDGE_GRACE_SECONDS = 1.0
# A capture and its gray copy; encoded only when sent to the model.
Shot = tuple[Image.Image, Image.Image]
# The ring around a step's target in approval screenshots: red on white, to stand out on light and dark windows.
MARK_RADIUS = 18
MARK_COLORS = ((255, 255, 255), (230, 40, 40))


def mark(png: bytes, points: Sequence[Point]) -> bytes:
    """The screenshot with a ring on each point a step acts on, and a line between a drag's two points."""
    image = Image.open(io.BytesIO(png)).convert("RGB")
    draw = ImageDraw.Draw(image)
    for color, width in zip(MARK_COLORS, (7, 3)):
        if len(points) == 2:
            draw.line([*points[0], *points[1]], fill=color, width=width)
        for x, y in points:
            r = MARK_RADIUS
            draw.ellipse((x - r, y - r, x + r, y + r), outline=color, width=width)
    return Frame.encode(image).png


def describe(note: str, frame: Frame, status: Status) -> str:
    text = f"{note}\nScreen {frame.width}x{frame.height}; coordinates are screenshot pixels from the top-left."
    return f"{text} {status.detail}." if status.detail else text


def _changes(old: Image.Image, new: Image.Image) -> Image.Image:
    """The pixels that differ between two gray screens, white on black. Screens of different sizes differ everywhere."""
    if old.size != new.size:
        return Image.new("L", new.size, 255)
    return ImageChops.difference(old, new).point(lambda value: 255 if value > PIXEL_DELTA else 0)


def _count(changes: Image.Image, around: Sequence[Point]) -> int:
    """White pixels on the whole screen or, with points, in the busiest patch around one of them."""
    if not around:
        return changes.histogram()[255]
    dx, dy = PATCH
    return max(changes.crop((x - dx, y - dy, x + dx, y + dy)).histogram()[255] for x, y in around)


def changed_pixels(before: Image.Image, after: Image.Image, around: Sequence[Point] = ()) -> int:
    """Pixels that differ, on the whole screen or in the busiest patch around `around`. NOISE or more is a change."""
    return _count(_changes(before, after), around)


def lasting_changed_pixels(
    seen: Image.Image, now: Image.Image, later: Image.Image, around: Sequence[Point] = ()
) -> int:
    """Like changed_pixels(seen, later), without what moved between now and later (marching ants, a spinner, video)."""
    # A box blur is non-zero exactly within MOVING_MARGIN of a moved pixel: the same as a MaxFilter, in 3 ms rather
    # than 70 ms with the GIL held.
    moving = _changes(now, later).filter(ImageFilter.BoxBlur(MOVING_MARGIN)).point(lambda value: 255 if value else 0)
    return _count(ImageChops.subtract(_changes(seen, later), moving), around)


async def diff(before: Image.Image, after: Image.Image, around: Sequence[Point] = ()) -> int:
    """Runs changed_pixels off the event loop, which it would otherwise hold up."""
    return await asyncio.to_thread(changed_pixels, before, after, around)


async def lasting_diff(seen: Image.Image, now: Image.Image, later: Image.Image, around: Sequence[Point] = ()) -> int:
    """Runs lasting_changed_pixels off the event loop."""
    return await asyncio.to_thread(lasting_changed_pixels, seen, now, later, around)


def _drawn(old: Image.Image, new: Image.Image, looks: dict[tuple[int, int], set[int]]) -> int:
    """Changed pixels from `old` to `new`, leaving out cells back to an earlier look. `looks` (by cell corner) holds
    each changed cell's looks so far and is updated in place."""
    if old.size != new.size:
        looks.clear()
        return _count(_changes(old, new), ())
    if not ImageChops.difference(old, new).getbbox():
        return 0  # unchanged, as most polls find it
    changes = _changes(old, new)
    drawn = 0
    # A float mean doesn't round a single pixel away.
    counts = changes.convert("F").reduce(CELL)
    for index, mean in enumerate(counts.get_flattened_data()):
        if not mean:
            continue
        x, y = index % counts.width * CELL, index // counts.width * CELL
        box = (x, y, x + CELL, y + CELL)
        seen = looks.setdefault((x, y), {hash(old.crop(box).tobytes())})
        look = hash(new.crop(box).tobytes())
        if look not in seen:
            seen.add(look)
            drawn += round(mean * CELL * CELL / 255)
    return drawn


def _compare(old: Image.Image, image: Image.Image, looks: dict[tuple[int, int], set[int]]) -> tuple[Image.Image, bool]:
    """`image` in gray, and whether something new was drawn since `old` (_drawn)."""
    new = image.convert("L")
    return new, _drawn(old, new, looks) >= NOISE


async def gray(computer: Computer) -> Image.Image:
    """The screen in gray; cheaper than an encoded screenshot."""
    image = await computer.image()
    return await asyncio.to_thread(image.convert, "L")


async def capture(computer: Computer) -> Shot:
    image = await computer.image()
    return image, await asyncio.to_thread(image.convert, "L")


async def settle_judged[T](
    computer: Computer, before: Image.Image, no_change_seconds: float, judge: Callable[[bytes], Awaitable[T]],
) -> tuple[Shot, T | None]:
    """Runs settle, and `judge` on the screen it returns. Judging restarts whenever the screen draws again, so it
    usually ends within the quiet wait. The judgment is None if not done JUDGE_GRACE_SECONDS after settling."""
    task: asyncio.Task[T] | None = None

    async def still(image: Image.Image) -> None:
        nonlocal task
        if task:
            task.cancel()
        png = (await asyncio.to_thread(Frame.encode, image)).png
        task = asyncio.create_task(judge(png))

    try:
        shot = await settle(computer, before, no_change_seconds, still)
        try:
            return shot, await asyncio.wait_for(asyncio.shield(task), JUDGE_GRACE_SECONDS)
        except TimeoutError:
            return shot, None
    finally:
        if task and not task.done():
            task.cancel()


async def settle(
    computer: Computer, before: Image.Image, no_change_seconds: float,
    still: Callable[[Image.Image], Awaitable[None]] | None = None,
) -> Shot:
    """Waits for drawing after `before` to stop, or `no_change_seconds` if nothing draws. A slow app launch is left
    to the agent rather than delaying every input. `still` gets each screen that may be the last: the first, and
    each unchanged poll after drawing (text printing letter by letter draws on every poll)."""
    loop = asyncio.get_running_loop()
    start = still_since = loop.time()
    looks: dict[tuple[int, int], set[int]] = {}
    image = await computer.image()
    gray, moved = await asyncio.to_thread(_compare, before, image, looks)
    if still:
        await still(image)
    drawing = False
    while True:
        now = loop.time()
        if moved and (now - still_since >= SETTLE_QUIET_SECONDS or now - start >= SETTLE_MAX_SECONDS):
            return image, gray
        if not moved and now - start >= no_change_seconds:
            return image, gray
        await asyncio.sleep(SETTLE_POLL_SECONDS)
        image = await computer.image()
        gray, changed = await asyncio.to_thread(_compare, gray, image, looks)
        if changed:
            moved, still_since, drawing = True, loop.time(), True
        elif drawing and still:
            drawing = False
            await still(image)
