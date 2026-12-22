import asyncio
import contextlib
import socket
import threading
import time
from types import SimpleNamespace

import pytest
from Xlib import X

from computer_use.computers import ComputerClosed, ComputerError, Status, x11
from computer_use.computers.rdp import SESSION_CLASS, RdpComputer
from computer_use.computers.x11 import NotAnswering, X11Computer, capture, xdotool_combo
from computer_use.desktops import wait_connected
from computer_use.desktop.keys import parse_combos


class RecordingX11(X11Computer):
    def __init__(self):
        super().__init__(":1")
        self.commands: list[tuple] = []
        self.pointer = (0, 0)

    async def cursor_position(self):
        return self.pointer

    async def _run(self, *args, timeout=None):
        self.commands.append(args)


def test_plain_x_keys_keep_their_own_keysyms():
    combos = parse_combos("Tab shift+Tab Escape Delete win")
    assert [xdotool_combo(combo) for combo in combos] == ["Tab", "shift+Tab", "Escape", "Delete", "super"]


class Keyboard:
    """An X keyboard map with codes 8-20: 10 is "a", 11 is space, the others empty."""

    def __init__(self):
        self.display = SimpleNamespace(info=SimpleNamespace(min_keycode=8, max_keycode=20))
        self.map = {code: (0, 0) for code in range(8, 21)}
        self.map[10], self.map[11] = (ord("a"), ord("A")), (ord(" "), ord(" "))
        self.events: list[tuple] = []  # what reached the display, in order: binds and key presses

    def get_keyboard_mapping(self, first, count):
        return [self.map[code] for code in range(first, first + count)]

    def change_keyboard_mapping(self, code, syms):
        self.map[code] = syms[0]
        self.events.append(("bind", code))

    def sync(self):
        pass

    def xtest_fake_input(self, kind, code, x=0, y=0):
        if kind == X.KeyPress:
            self.events.append(("press", code, self.map[code][0]))


class KeyboardX11(RecordingX11):
    def __init__(self):
        super().__init__()
        self.keyboard = Keyboard()

    def _lasting(self):
        self._xtest = self.keyboard
        return self.keyboard


def typed(keyboard: Keyboard) -> str:
    return "".join(chr(sym) if sym < 0x01000000 else chr(sym - 0x01000000) for kind, *rest in keyboard.events
                   if kind == "press" for code, sym in [rest])


def test_text_is_bound_to_keys_of_its_own_before_any_is_pressed(monkeypatch):
    monkeypatch.setattr(x11, "REBOUND_SECONDS", 0)
    monkeypatch.setattr(x11, "TYPE_KEY_SECONDS", 0)
    computer = KeyboardX11()
    asyncio.run(computer.type_text("體體 a繁A"))
    events = computer.keyboard.events
    assert typed(computer.keyboard) == "體體 a繁A"
    first_press = next(n for n, event in enumerate(events) if event[0] == "press")
    assert all(event[0] == "bind" for event in events[:first_press]) and first_press == 3  # 體, 繁, A: once each
    assert all(event[0] == "press" for event in events[first_press:])  # no key rebound while text is typed


def test_text_longer_than_the_free_keys_goes_in_batches_and_lines_end_with_enter(monkeypatch):
    monkeypatch.setattr(x11, "REBOUND_SECONDS", 0)
    monkeypatch.setattr(x11, "TYPE_KEY_SECONDS", 0)
    computer = KeyboardX11()  # 11 free codes
    text = "零一二三四五六七八九十百千萬億"
    asyncio.run(computer.type_text(text + "\n" + text))
    assert typed(computer.keyboard) == text + text
    assert ("xdotool", "key", "--delay", "12", "Return") in computer.commands


def test_a_move_goes_straight_to_the_point():
    x11 = RecordingX11()
    asyncio.run(x11.move((10, 20)))
    assert x11.commands == [("xdotool", "mousemove", "--sync", "10", "20")]


def test_a_closed_computer_sends_and_sees_nothing_more():
    # Its display may be another desktop's once it was disconnected, as a live view may still hold it.
    closed = X11Computer(":1")
    asyncio.run(closed.close())
    with pytest.raises(ComputerError, match="closed"):
        asyncio.run(closed.press([["enter"]]))
    with pytest.raises(ComputerError, match="closed"):
        asyncio.run(closed.screenshot())
    assert asyncio.run(closed.next_change(4, 0.01)) == 4


def test_a_capture_reads_the_screen_as_x_draws_it():
    pixels = [[(3, 2, 1), (6, 5, 4), (9, 8, 7)], [(12, 11, 10), (15, 14, 13), (18, 17, 16)]]
    data = bytes(value for row in pixels for red, green, blue in row for value in (blue, green, red, 0))  # X's order
    root = SimpleNamespace(get_geometry=lambda: SimpleNamespace(width=3, height=2),
                           get_image=lambda *_: SimpleNamespace(depth=24, data=data))
    image = capture(SimpleNamespace(screen=lambda: SimpleNamespace(root=root)))
    assert image.mode == "RGB" and [[image.getpixel((x, y)) for x in range(3)] for y in range(2)] == pixels


class Server:
    """An X connection over a socket pair. Once stopped, a call waits for an answer, as python-xlib does (without the
    GIL), until the server resumes or the client's end is shut."""

    def __init__(self):
        self.client, self.server = socket.socketpair()
        self.display = SimpleNamespace(socket=self.client)  # where python-xlib keeps it
        self.stopped = False
        self.calls = 0
        self.sent: list[tuple] = []

    def stop(self):
        self.stopped = True

    def resume(self):
        self.stopped = False
        self.server.send(b"\0")

    def answer(self):
        self.calls += 1
        if self.stopped and not self.client.recv(1):
            raise OSError("connection closed")
        down = set()
        for kind, detail in self.sent:
            if kind == X.ButtonPress:
                down.add(detail)
            elif kind == X.ButtonRelease:
                down.discard(detail)
        return SimpleNamespace(root_x=1, root_y=2, mask=X.Button1Mask if 1 in down else 0)

    def query_keymap(self):
        return [0] * 32

    def xtest_fake_input(self, *event, **point):
        self.sent.append(event)

    def sync(self):
        self.answer()

    def screen(self):
        session = SimpleNamespace(get_attributes=lambda: SimpleNamespace(map_state=X.IsViewable),
                                  get_wm_class=lambda: ("xfreerdp", SESSION_CLASS), query_tree=lambda: [])
        tree = lambda: (self.answer(), SimpleNamespace(children=[session]))[1]  # noqa: E731
        return SimpleNamespace(root=SimpleNamespace(query_pointer=self.answer, query_tree=tree))

    def close(self):
        self.client.close()


@pytest.fixture
def server(monkeypatch):
    monkeypatch.setattr(x11, "X_TIMEOUT_SECONDS", 0.3)
    server = Server()
    yield server
    server.stopped = False
    with contextlib.suppress(OSError):
        server.server.send(b"\0")  # free any call still waiting
    server.client.close()
    server.server.close()
    deadline = time.monotonic() + 5
    while x11.Worker.held_up and time.monotonic() < deadline:  # the freed calls return
        time.sleep(0.01)
    assert not x11.Worker.held_up


async def eventually(check, seconds=5):
    deadline = time.monotonic() + seconds
    while not await check():
        assert time.monotonic() < deadline
        await asyncio.sleep(0.01)


async def connected(computer) -> bool:
    return (await computer.status()).connected


async def responsive(call):
    """`call`'s result, and the longest the event loop went without running while it ran."""
    longest, last, done = 0.0, time.monotonic(), False

    async def tick():
        nonlocal longest, last
        while not done:
            await asyncio.sleep(0.005)
            now = time.monotonic()
            longest, last = max(longest, now - last), now

    ticker = asyncio.create_task(tick())
    try:
        return await call, longest
    finally:
        done = True
        await ticker


async def test_a_stopped_x_server_makes_only_its_desktop_unreachable_until_it_resumes(server):
    computer = X11Computer(":1")
    computer._xtest = server
    assert (await computer.status()).connected
    server.stop()
    started = time.monotonic()
    status, longest = await responsive(computer.status())
    assert status == Status(False, "X display :1: not answering", final=True, reason="unreachable")
    assert 0.3 <= time.monotonic() - started < 2 and longest < 0.2  # other requests kept being served

    calls, started = server.calls, time.monotonic()
    assert not (await computer.status()).connected  # while it is held up, calls fail at once, not queue
    with pytest.raises(NotAnswering, match="not answering"):
        await computer.cursor_position()
    with pytest.raises(NotAnswering):
        await computer.press([["enter"]])  # no xdotool left waiting for it either
    assert server.calls == calls and time.monotonic() - started < 0.2

    server.resume()
    await eventually(lambda: connected(computer))
    assert await computer.cursor_position() == (1, 2)


async def test_a_connect_that_hangs_times_out_and_the_desktop_recovers_once_it_answers(server, monkeypatch):
    answering = threading.Event()

    def connect(name):
        answering.wait()
        return server

    monkeypatch.setattr(x11.xlib, "Display", connect)
    computer = X11Computer(":1")
    try:
        status, longest = await responsive(computer.status())
        assert (status.connected, status.final, status.reason) == (False, True, "unreachable") and longest < 0.2
        with pytest.raises(NotAnswering):
            await computer.image()
        assert await computer.next_change(4, 0.01) == 4
        assert not computer._no_changes  # still watches for changes once it answers
    finally:
        answering.set()
    await eventually(lambda: connected(computer))


async def test_a_connect_that_answers_after_closing_is_closed_unused(server, monkeypatch):
    answering = threading.Event()

    def connect(name):
        answering.wait()
        return server

    monkeypatch.setattr(x11.xlib, "Display", connect)
    computer = X11Computer(":1")
    try:
        with pytest.raises(NotAnswering):
            await computer.mouse_button(True)
        await computer.close()
    finally:
        answering.set()
    computer._worker._thread.join(1)
    assert server.client.fileno() == -1 and server.sent == [] and computer._xtest is None


async def test_closing_frees_the_thread_a_stopped_server_holds(server):
    computer = X11Computer(":1")
    computer._xtest = server
    server.stop()
    assert not (await computer.status()).connected
    await computer.close()
    computer._worker._thread.join(1)
    assert not computer._worker._thread.is_alive()


async def test_an_rdp_session_whose_display_stops_answering_is_disconnected_until_it_answers(server, tmp_path):
    rdp = RdpComputer(":1", tmp_path / "rdp-keyboard")
    rdp._xtest = server
    assert await rdp.status() == Status(True, "RDP session: connected")
    server.stop()
    status, longest = await responsive(rdp.status())
    assert (status.connected, status.final, status.reason) == (False, True, "unreachable") and longest < 0.2
    assert "not answering" in status.detail
    server.resume()
    await eventually(lambda: connected(rdp))


async def test_new_computers_for_a_display_still_held_up_start_no_more_threads(server, monkeypatch):
    answering = threading.Event()

    def connect(name):
        answering.wait()
        return server

    monkeypatch.setattr(x11.xlib, "Display", connect)
    try:
        for _ in range(5):  # a reconnect each, while the server stays stopped
            computer = X11Computer(":7")
            assert not (await computer.status()).connected
            await computer.close()
        assert [thread.name for thread in threading.enumerate()].count("X :7") == 1
    finally:
        answering.set()


async def test_a_call_queued_behind_a_held_up_one_never_runs(server):
    computer = X11Computer(":1")
    computer._xtest = server
    server.stop()
    looking = asyncio.create_task(computer.status())
    await asyncio.sleep(0.05)
    with pytest.raises(NotAnswering):
        await computer.mouse_button(True)  # queued behind the status, which holds the thread
    assert not (await looking).connected
    server.resume()
    await eventually(lambda: connected(computer))
    assert server.sent == []


async def test_input_that_lands_after_its_caller_gave_up_is_let_go_of(server):
    computer = X11Computer(":1")
    computer._xtest = server
    server.stop()
    with pytest.raises(NotAnswering):
        await computer.mouse_button(True)  # pressed, then held up waiting for the server
    server.resume()
    await eventually(lambda: connected(computer))
    assert server.sent == [(X.ButtonPress, 1), (X.ButtonRelease, 1)]


async def test_connecting_a_desktop_whose_display_is_not_answering_ends_at_once(server):
    computer = X11Computer(":1")
    computer._xtest = server
    server.stop()
    started = time.monotonic()
    status = await wait_connected(SimpleNamespace(computer=computer))  # not the minute an RDP sign-in gets
    assert (status.connected, status.reason) == (False, "unreachable") and time.monotonic() - started < 2


async def test_a_capture_cut_short_by_closing_says_the_connection_closed(server):
    def get_image(*_):
        server.client.recv(1)  # waits for the stopped server, until close shuts the socket
        raise TypeError("object of type 'NoneType' has no len()")  # what python-xlib raises then

    root = SimpleNamespace(get_geometry=lambda: SimpleNamespace(width=1, height=1), get_image=get_image)
    server.screen = lambda: SimpleNamespace(root=root)
    computer = X11Computer(":1")
    computer._xtest = server
    server.stop()
    capturing = asyncio.create_task(computer.image())
    await asyncio.sleep(0.05)
    await computer.close()
    with pytest.raises(ComputerClosed, match="this connection was closed"):
        await capturing
