"""Linux desktops this host starts, through a fake desktop launcher: each user's own, a display linked to each, shut
down with their files kept, deleted with them, and found again as they connect after a restart. Display sockets and the launcher's
client's server are Unix sockets in /tmp, which the no-network rule allows; nothing else opens a socket."""

import asyncio
import contextlib
import json
import os
import shutil
import socket
import socketserver
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler
from pathlib import Path

import httpx
import pytest
from langchain_core.messages import AIMessage
from langchain_core.utils.function_calling import convert_to_openai_tool

from computer_use import adapters, server
from computer_use.adapters import build_stores
from computer_use.agent.computer_agent import DesktopPicker, DesktopResource
from computer_use.computers import ComputerError
from computer_use import local_desktops as local_module
from computer_use.local_desktops import (
    DesktopLauncher, LauncherError, LocalDesktops, LocalExchange, display_links, linked_display,
)
from computer_use import desktops as desktops_module
from computer_use.desktops import Desktops
from computer_use.prompts.computer import listed_computers, no_computer
from computer_use.server import create_app
from computer_use.storage.desktops import ADJECTIVES, ANIMALS, DesktopSpec
from computer_use.events import CREATE_LINUX_COMPUTER
from computer_use.tools.computers import create_computer_tool
from computer_use.tools.tasks import START_TASK
from conftest import FakeComputer, events_of, run_turn, tool_call, use_script

LINUX = DesktopSpec("linux", "Linux", "local", os="linux")
BOB = "b" * 32
key = LocalDesktops.key


@pytest.fixture(autouse=True)
def locked_by_me(monkeypatch):
    """Display folders here are the test's own, not root's."""
    monkeypatch.setattr(LocalDesktops, "LOCKED_BY", os.getuid())


class FakeLauncher:
    """The launcher's answers, kept in memory: which desktops exist and run, and every call made. A started desktop
    opens its display: a socket in its folder under `displays`."""

    def __init__(self, displays: Path):
        self.displays = displays
        self.containers: dict[str, str] = {}  # key: when it started, "" once it ended
        self.homes: set[str] = set()
        self.calls: list[tuple[str, str]] = []
        self.fail: LauncherError | None = None  # raised by the next change
        self.refused: set[str] = set()  # keys whose every change fails
        self.up = True
        self.starts = 0
        self.sockets: list[socket.socket] = []
        self.full = False  # no room for a desktop that does not run

    def reachable(self) -> bool:
        return self.up

    def display_socket(self, key: str) -> Path:
        return self.displays / key / "X0"

    async def _change(self, action: str, key: str) -> None:
        self.calls.append((action, key))
        if self.fail is not None:
            failure, self.fail = self.fail, None
            raise failure
        if key in self.refused:
            raise LauncherError(f"the desktop launcher: docker failed for {key}")

    async def start(self, key: str) -> str:
        await self._change("start", key)
        if not self.containers.get(key):
            if self.full:
                raise LauncherError("the desktop launcher: the host has 1024 MiB of memory available", "host_full")
            self.starts += 1
            self.containers[key] = f"2026-12-19T10:00:{self.starts:02}Z"
            self.open_display(key)
        self.homes.add(key)
        return self.containers[key]

    def open_display(self, key: str) -> None:
        path = self.display_socket(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.unlink(missing_ok=True)
        listener = socket.socket(socket.AF_UNIX)
        listener.bind(str(path))
        self.sockets.append(listener)
        path.parent.chmod(0o755)  # locked, as the launcher leaves it

    async def stop(self, key: str) -> None:
        await self._change("stop", key)
        self.containers.pop(key, None)

    async def remove(self, key: str) -> None:
        await self._change("remove", key)
        self.containers.pop(key, None)
        self.homes.discard(key)
        shutil.rmtree(self.displays / key, ignore_errors=True)

    async def close(self) -> None:
        pass


@pytest.fixture
def made():
    return {}


@pytest.fixture
def launcher():
    displays = Path(tempfile.mkdtemp(prefix="displays-", dir="/tmp"))  # a socket's path is short
    fake = FakeLauncher(displays)
    yield fake
    for listener in fake.sockets:
        listener.close()
    shutil.rmtree(displays)


@pytest.fixture
def links(tmp_path) -> Path:
    return tmp_path / "X11-unix"


def build(made):
    def computer(spec, folder):
        return made.setdefault((folder / "display").read_text().strip(), FakeComputer())

    return computer


def desktops_with(settings, store, made, launcher, links) -> Desktops:
    return Desktops(settings.sessions_dir, settings.data_dir / "desktops", store, build(made),
                    lambda secrets, control: None, local=LocalDesktops(launcher, settings.sessions_dir, links))


@pytest.fixture
async def desktops(settings, made, launcher, links):
    built = desktops_with(settings, build_stores(settings).desktops, made, launcher, links)
    yield built
    await built.close()


def again(desktops: Desktops) -> Desktops:
    """The same deployment after a restart, or its other server: no desktop found yet."""
    return Desktops(desktops.folder, desktops.state, desktops.store, desktops.build_computer, desktops.build_tools,
                    local=desktops.local)


def ids(desktops: list) -> list[str]:
    return [each.spec.id for each in desktops]


async def test_a_local_desktop_starts_on_connecting_with_a_display_linked_to_its_socket(desktops, launcher, links, made):
    await desktops.store.save("local", LINUX)
    desktop = await desktops.connect("local", "linux")
    assert launcher.calls == [("start", key("local", "linux"))] and (desktop.os, desktop.spec) == ("linux", LINUX)
    assert display_links(links) == {1000: str(launcher.display_socket(key("local", "linux")))}
    assert (desktops.folder / "local" / "linux" / "display").read_text() == ":1000"
    assert ids(await again(desktops).connected()) == ["linux"]
    assert ":1000" in made


async def test_a_local_desktop_passes_files_through_its_own_shared_folder_whatever_the_commands(desktops):
    await desktops.store.save("local", LINUX)
    exchange = (await desktops.connect("local", "linux")).exchange(commands=False)
    assert isinstance(exchange, LocalExchange) and exchange.key == key("local", "linux")


async def test_connecting_a_running_desktop_again_keeps_it_running_on_its_display(desktops, launcher, links):
    await desktops.store.save("local", LINUX)
    await desktops.connect("local", "linux")
    await desktops.connect("local", "linux")
    assert [action for action, _ in launcher.calls] == ["start", "start"] and launcher.starts == 1
    assert list(display_links(links)) == [1000] and ids(await desktops.connected()) == ["linux"]


def test_a_display_number_is_the_first_free_one_and_a_desktops_own_link_is_kept(tmp_path):
    links = tmp_path / "X11-unix"
    links.mkdir()
    (links / "X1000").write_text("")  # taken by something else
    os.symlink(tmp_path / "elsewhere" / "X0", links / "X1001")
    assert linked_display(links, tmp_path / "mine" / "X0") == ":1002"
    assert linked_display(links, tmp_path / "mine" / "X0") == ":1002"
    assert linked_display(links, tmp_path / "other" / "X0") == ":1003"


async def test_a_session_whose_display_no_longer_leads_to_its_own_socket_is_not_connected(desktops, launcher, links):
    await desktops.store.save("local", LINUX)
    await desktops.connect("local", "linux")
    socket_path = launcher.display_socket(key("local", "linux"))
    (links / "X1000").unlink()
    os.symlink(launcher.display_socket("f" * 32), links / "X1000")  # retargeted
    assert await again(desktops).connected() == []
    (links / "X1000").unlink()
    os.symlink(socket_path, links / "X1000")
    assert ids(await again(desktops).connected()) == ["linux"]
    socket_path.unlink()
    os.symlink(launcher.display_socket("f" * 32), socket_path)  # a link the desktop made in its place
    assert await again(desktops).connected() == []
    (links / "X1000").unlink()  # removed
    assert await again(desktops).connected() == []


async def test_a_desktop_whose_display_folder_is_not_locked_is_not_connected(desktops, launcher, monkeypatch):
    await desktops.store.save("local", LINUX)
    await desktops.connect("local", "linux")
    folder = launcher.display_socket(key("local", "linux")).parent
    folder.chmod(0o1777)  # still the desktop's, as after a start cut short
    assert await again(desktops).connected() == []
    folder.chmod(0o755)
    monkeypatch.setattr(LocalDesktops, "LOCKED_BY", os.getuid() + 1)  # locked, but not by the launcher
    assert await again(desktops).connected() == []


async def test_a_desktop_that_ended_and_started_again_is_a_new_session(desktops, launcher):
    await desktops.store.save("local", LINUX)
    first = await desktops.connect("local", "linux")
    launcher.containers[key("local", "linux")] = ""  # it ended; the next start makes it again
    second = await desktops.connect("local", "linux")
    assert second is not first and first.computer.closed and launcher.starts == 2


async def test_a_failed_start_leaves_no_session(desktops, launcher, links):
    await desktops.store.save("local", LINUX)
    await desktops.connect("local", "linux")
    launcher.containers[key("local", "linux")] = ""
    launcher.fail = LauncherError("the desktop launcher: the desktop did not open its display", "start_failed")
    with pytest.raises(LauncherError, match="Linux did not start: the desktop launcher") as refused:
        await desktops.connect("local", "linux")
    assert refused.value.reason == "start_failed"
    assert await desktops.connected() == [] and display_links(links) == {}
    assert not (desktops.folder / "local" / "linux").exists()


async def test_two_users_desktops_of_one_id_are_two_desktops_each_its_owners(desktops, launcher, links):
    for user in ("local", BOB):
        await desktops.store.save(user, LINUX)
        await desktops.connect(user, "linux")
    assert key("local", "linux") != key(BOB, "linux")
    assert sorted(launcher.containers) == sorted([key("local", "linux"), key(BOB, "linux")])
    assert len(display_links(links)) == 2
    mine, = await desktops.connected_of("local")
    bobs, = await desktops.connected_of(BOB)
    assert mine.computer is not bobs.computer


async def test_shutting_a_desktop_down_stops_it_and_keeps_it_saved_with_its_files(desktops, launcher, links):
    await desktops.store.save("local", LINUX)
    await desktops.connect("local", "linux")
    await desktops.disconnect("local", "linux")
    assert launcher.calls[-1] == ("stop", key("local", "linux")) and key("local", "linux") in launcher.homes
    assert display_links(links) == {} and not (desktops.folder / "local" / "linux").exists()
    assert await desktops.connected() == [] and await desktops.store.get("local", "linux") == LINUX


async def test_a_desktop_the_launcher_does_not_stop_stays_connected(desktops, launcher):
    await desktops.store.save("local", LINUX)
    await desktops.connect("local", "linux")
    launcher.fail = LauncherError("the desktop launcher is not running", "launcher_off")
    with pytest.raises(ComputerError) as refused:
        await desktops.disconnect("local", "linux")
    assert refused.value.reason == "launcher_off" and ids(await desktops.connected()) == ["linux"]


async def test_deleting_a_desktop_removes_it_with_its_files_before_its_record(desktops, launcher, links):
    await desktops.store.save("local", LINUX)
    await desktops.connect("local", "linux")
    launcher.fail = LauncherError("the desktop launcher: docker failed")
    with pytest.raises(LauncherError):
        await desktops.delete("local", "linux")
    assert await desktops.store.get("local", "linux") == LINUX and key("local", "linux") in launcher.homes
    assert await desktops.delete("local", "linux")  # connected or not
    assert launcher.calls[-1] == ("remove", key("local", "linux")) and key("local", "linux") not in launcher.homes
    assert await desktops.store.get("local", "linux") is None and display_links(links) == {}
    assert await desktops.connected() == []


@pytest.mark.parametrize("by", ["connect", "task"])
async def test_after_a_restart_a_running_desktop_is_not_connected_until_used_then_found_again(
    desktops, launcher, links, by,
):
    await desktops.store.save("local", LINUX)
    await desktops.connect("local", "linux")
    shutil.rmtree(links)  # a new runtime container: its display links are gone; the sessions folder stays

    restarted = again(desktops)
    assert await restarted.connected() == []
    if by == "connect":
        await restarted.connect("local", "linux")
    else:
        assert await DesktopResource(restarted, "local", "linux").acquire("20261219-120000") is None

    assert ids(await restarted.connected()) == ["linux"]
    assert launcher.starts == 1 and launcher.calls == [("start", key("local", "linux"))] * 2  # the same container
    assert display_links(links) == {1000: str(launcher.display_socket(key("local", "linux")))}
    await restarted.close()


async def test_a_task_starts_again_a_local_desktop_that_ended(desktops, launcher, made):
    await desktops.store.save("local", LINUX)
    await desktops.connect("local", "linux")
    made[":1000"].connected = False  # it ended
    launcher.containers[key("local", "linux")] = ""
    started = launcher.start

    async def comes_up(key):
        made[":1000"].connected = True
        return await started(key)

    launcher.start = comes_up
    assert await DesktopResource(desktops, "local", "linux").acquire("20261219-120000") is None
    assert launcher.starts == 2


async def test_no_local_computer_is_made_while_the_launcher_is_down(desktops, launcher):
    launcher.up = False
    with pytest.raises(ComputerError) as refused:
        await desktops.create_local("local")
    assert refused.value.reason == "launcher_off" and await desktops.store.list("local") == []


FUN_NAMES = {f"{adjective} {animal}" for adjective in ADJECTIVES for animal in ANIMALS}


async def test_a_created_computer_has_a_fun_name_not_used_before_and_a_user_has_two_at_most(desktops, launcher):
    first, second = [await desktops.create_local("local") for _ in range(2)]
    assert {first.name, second.name} <= FUN_NAMES and first.name != second.name and first.id != second.id
    assert (first.kind, first.os) == ("local", "linux") and launcher.calls == []  # saved, not started
    with pytest.raises(ComputerError) as refused:
        await desktops.create_local("local")
    assert refused.value.reason == "user_limit"
    assert str(refused.value) == "no new local computer: each user has at most 2 local computers"
    named = [await desktops.create_local(BOB, DesktopSpec(id, "Lab", "local", os="linux")) for id in ("a", "b")]
    assert [each.name for each in named] == ["Lab", "Lab 2"]


async def test_computers_created_at_once_stay_within_the_users_limit(desktops, launcher, monkeypatch):
    listed = desktops.store.list

    async def listing(user):  # each creation waits for the store, as a database does
        await asyncio.sleep(0)
        return await listed(user)

    monkeypatch.setattr(desktops.store, "list", listing)
    made_at_once = await asyncio.gather(*(desktops.create_local("local") for _ in range(3)), return_exceptions=True)
    assert sum(isinstance(each, ComputerError) for each in made_at_once) == 1
    assert len({each.name for each in await desktops.store.list("local")}) == 2


def offers(binding, name: str) -> bool:
    return any(getattr(each, "name", None) == name for each in binding["tools"])  # hosted tools are dicts


def names_a_computer(binding) -> bool:
    start = next(each for each in binding["tools"] if each.name == START_TASK)
    return "computer" in convert_to_openai_tool(start)["function"]["parameters"]["properties"]


async def test_the_main_agent_creates_a_linux_computer_and_hands_it_a_task_in_the_same_turn(
    settings, desktops, launcher, monkeypatch,
):
    monkeypatch.setattr(desktops_module, "token_hex", lambda _: "a1b2c3d4e5f6")
    create = AIMessage(content="", tool_calls=[tool_call("m0", CREATE_LINUX_COMPUTER)])
    hand = AIMessage(content="", tool_calls=[tool_call(
        "m1", START_TASK, agent="computer", title="Look", task="Look at the screen.", computer="a1b2c3d4e5f6")])
    computer_model, main_model = use_script(monkeypatch, [AIMessage("Looked.")], main=[create, hand, AIMessage("Done.")])

    result = await run_turn(settings, "look something up for me", max_steps=10, desktops=desktops)

    # With none saved yet, the agent hears so, may create one and may name it.
    first = main_model.bindings[0]
    assert offers(first, CREATE_LINUX_COMPUTER) and names_a_computer(first)
    assert any(listed_computers([]) in message.text for message in main_model.received[0])
    (saved,) = await desktops.store.list("local")
    created = next(each for each in events_of(settings, result.run) if each.get("tool") == CREATE_LINUX_COMPUTER)
    assert created["computer"] == {"id": "a1b2c3d4e5f6", "name": saved.name} and saved.name in FUN_NAMES
    # The task that named it started it, and it is kept after the task.
    assert ("start", key("local", "a1b2c3d4e5f6")) in launcher.calls and computer_model.received
    assert result.reply == "Done." and saved.id == "a1b2c3d4e5f6"


async def test_with_the_launcher_down_the_agent_hears_no_computer_can_connect_and_cannot_create_one(
    settings, desktops, launcher, monkeypatch,
):
    await desktops.store.save("local", LINUX)
    launcher.up = False
    _, main_model = use_script(monkeypatch, [], main=[AIMessage("None can be used now.")])
    await run_turn(settings, "which computers do I have?", max_steps=10, desktops=desktops)
    assert any("The user has no computer that can connect now." in message.text for message in main_model.received[0])
    assert not offers(main_model.bindings[0], CREATE_LINUX_COMPUTER)
    assert (await DesktopPicker(desktops, "local").pick(None))[0] == no_computer(False)


async def test_a_task_handed_over_unnamed_with_a_computer_still_being_created_finds_none_and_says_so(
    settings, desktops, launcher, monkeypatch,
):
    """Calls in one reply run together: the task may come first. The agent then has both results, the refusal and the
    new computer's id, to hand it over again."""
    monkeypatch.setattr(desktops_module, "token_hex", lambda _: "a1b2c3d4e5f6")
    create = desktops.create_local

    async def creating(*args):  # long enough for the task to look first
        await asyncio.sleep(0.05)
        return await create(*args)

    monkeypatch.setattr(desktops, "create_local", creating)
    both = AIMessage(content="", tool_calls=[
        tool_call("m0", CREATE_LINUX_COMPUTER),
        tool_call("m1", START_TASK, agent="computer", title="Look", task="Look at the screen.")])
    computer_model, main_model = use_script(monkeypatch, [], main=[both, AIMessage("It needs another try.")])

    await run_turn(settings, "look something up for me", max_steps=10, desktops=desktops)

    assert [each.id for each in await desktops.store.list("local")] == ["a1b2c3d4e5f6"]
    assert launcher.calls == [] and computer_model.received == []  # nothing ran, nothing started
    results = {each.tool_call_id: each.text for each in main_model.received[1] if hasattr(each, "tool_call_id")}
    assert no_computer(True) in results["m1"] and "id a1b2c3d4e5f6" in results["m0"]


async def test_a_computer_that_cannot_be_created_tells_the_agent_why(desktops, launcher):
    tool = create_computer_tool(desktops, "local")
    for id in ("one", "two"):
        await desktops.store.save("local", DesktopSpec(id, id, "local", os="linux"))
    refused = await tool.ainvoke(tool_call("m0", CREATE_LINUX_COMPUTER))
    assert (refused.status, refused.content) == ("error", "Not created: each user has at most 2 local computers.")
    launcher.up = False
    refused = await create_computer_tool(desktops, BOB).ainvoke(tool_call("m0", CREATE_LINUX_COMPUTER))
    assert refused.content == "Not created: this runtime starts no local computers now."


async def test_a_task_with_no_computer_hears_whether_one_can_be_created(settings, desktops, monkeypatch):
    assert (await DesktopPicker(desktops, "local").pick(None))[0] == no_computer(True)
    desktops.local = None
    assert (await DesktopPicker(desktops, "local").pick(None))[0] == no_computer(False)
    _, main_model = use_script(monkeypatch, [], main=[AIMessage("There is no computer to use.")])
    await run_turn(settings, "look something up for me", max_steps=10, desktops=desktops)
    # Without local computers, nothing to create and, with one computer at most, nothing to name.
    assert not offers(main_model.bindings[0], CREATE_LINUX_COMPUTER) and not names_a_computer(main_model.bindings[0])


async def test_with_the_launcher_down_local_computers_say_so_and_are_not_offered(desktops, launcher):
    await desktops.store.save("local", LINUX)
    assert desktops.refusal(LINUX) == "" and (await DesktopPicker(desktops, "local").pick(None)).id == "linux"
    launcher.up = False
    assert desktops.refusal(LINUX) == "launcher_off" and await desktops.usable("local") == []
    desktops.local = None
    assert desktops.refusal(LINUX) == "launcher_off" and await desktops.usable("local") == []


async def test_a_runtime_several_people_sign_in_to_offers_local_computers(settings):
    with listening() as path:
        proxied = settings.model_copy(update={"auth": "proxy", "desktop_launcher": path})
        desktops = adapters.build_desktops(proxied, build_stores(proxied).desktops)
        try:
            assert desktops.refusal(LINUX) == ""
        finally:
            await desktops.close()


ALICE, BOB_SIGNED_IN = {"X-Forwarded-User": "alice@example.com"}, {"X-Forwarded-User": "bob@example.com"}


@contextlib.asynccontextmanager
async def served(settings, monkeypatch, made, launcher, links):
    monkeypatch.setattr(server, "build_desktops", lambda settings, store: desktops_with(
        settings, store, made, launcher, links))
    app = create_app(settings.model_copy(update={"auth": "proxy"}), max_steps=10)
    async with app.router.lifespan_context(app), httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://localhost",
    ) as api:
        yield api


async def test_through_the_api_a_users_local_computer_is_theirs_alone(settings, monkeypatch, made, launcher, links):
    async with served(settings, monkeypatch, made, launcher, links) as api:
        created = (await api.post("/api/desktops", json={"name": "Linux", "kind": "local"}, headers=ALICE)).json()
        assert created["reason"] == "" and created["os"] == "linux"
        connected = await api.post(f"/api/desktops/{created['id']}/connect", headers=ALICE)
        assert connected.status_code == 200 and connected.json()["status"]["connected"] is True
        assert (await api.get("/api/desktops", headers=BOB_SIGNED_IN)).json() == {"items": [], "connected": []}
        for path in ("connect", "disconnect"):
            assert (await api.post(f"/api/desktops/{created['id']}/{path}", headers=BOB_SIGNED_IN)).status_code == 404
        assert (await api.get(f"/api/desktops/{created['id']}/screen", headers=BOB_SIGNED_IN)).status_code == 404
        assert (await api.delete(f"/api/desktops/{created['id']}", headers=BOB_SIGNED_IN)).status_code == 404
        assert (await api.post(f"/api/desktops/{created['id']}/disconnect", headers=ALICE)).status_code == 200
        assert (await api.delete(f"/api/desktops/{created['id']}", headers=ALICE)).status_code == 200
        assert [action for action, _ in launcher.calls] == ["start", "stop", "remove"]


async def test_the_api_answers_a_full_user_409_and_a_launcher_that_fails_503(settings, monkeypatch, made, launcher, links):
    async with served(settings, monkeypatch, made, launcher, links) as api:
        made_ids = [(await api.post("/api/desktops", json={"name": "Linux", "kind": "local"}, headers=ALICE)).json()["id"]
                    for _ in range(2)]
        full = await api.post("/api/desktops", json={"name": "Linux", "kind": "local"}, headers=ALICE)
        assert (full.status_code, full.json()["reason"]) == (409, "user_limit")
        launcher.fail = LauncherError("the desktop launcher is not running", "launcher_off")
        deleted = await api.delete(f"/api/desktops/{made_ids[0]}", headers=ALICE)
        assert (deleted.status_code, deleted.json()["reason"]) == (503, "launcher_off")
        launcher.up = False
        off = await api.post("/api/desktops", json={"name": "Linux", "kind": "local"}, headers=BOB_SIGNED_IN)
        assert (off.status_code, off.json()["reason"]) == (503, "launcher_off")


# --- the launcher's client ---


class Launcher(BaseHTTPRequestHandler):
    """Answers each request with the server's next (status, body), after waiting `delay` seconds if one is given."""

    def do_POST(self):
        self._answer()

    def _answer(self):
        self.server.heard.append((self.command, self.path, self.rfile.read(int(self.headers.get("Content-Length", 0)))))
        status, body, *delay = self.server.answers.pop(0)
        time.sleep(delay[0] if delay else 0)
        data = json.dumps(body).encode()
        with contextlib.suppress(OSError):  # the client may have given up
            self.send_response(status)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    def log_message(self, *args):
        pass


@contextlib.contextmanager
def launcher_at(answers: list[tuple]):
    folder = tempfile.mkdtemp(dir="/tmp")  # a socket's path is short
    path = f"{folder}/launcher.sock"
    served = socketserver.UnixStreamServer(path, Launcher)
    served.answers, served.heard = answers, []
    thread = threading.Thread(target=served.serve_forever, daemon=True)
    thread.start()
    try:
        yield path, served.heard
    finally:
        served.shutdown()
        served.server_close()
        shutil.rmtree(folder)


async def test_the_launchers_client_sends_keys_and_maps_its_failures_to_reasons(monkeypatch):
    monkeypatch.setattr(local_module, "CHANGE_SECONDS", 0.2)
    with launcher_at([
        (200, {"key": "a" * 32, "started_at": "2026-12-19T10:00:00Z"}),
        (500, {"error": "the host has 1024 MiB of memory available", "code": "host_full"}),
        (500, {"error": "the desktop did not open its display in 30 s", "code": "start_failed", "log": "Xvfb: no"}),
        (500, {"error": "docker: daemon down", "code": "docker"}),
        (500, {"error": "docker: daemon down", "code": "docker"}),
        (200, ["not", "an", "object"]),
        (500, "not an object"),
        (200, {"stopped": True}, 0.5),
        (200, {"key": "a" * 32}, 0.5),
    ]) as (path, heard):
        client = DesktopLauncher(path, Path("/desktops"))
        try:
            assert await client.start("a" * 32) == "2026-12-19T10:00:00Z"
            failures = []
            for call in (client.start, client.start, client.start, client.stop, client.start, client.remove,
                         client.stop, client.start):
                with pytest.raises(LauncherError) as failed:
                    await call("a" * 32)
                failures.append((failed.value.reason, str(failed.value)))
        finally:
            await client.close()
    assert [(method, path, json.loads(body)) for method, path, body in heard[:1]] == [("POST", "/start", {"key": "a" * 32})]
    # A start's failure is start_failed unless the launcher says otherwise; another change's has no reason, even a
    # timeout.
    assert [reason for reason, _ in failures] == [
        "host_full", "start_failed", "start_failed", "", "start_failed", "", "", "start_failed"]
    assert "Xvfb: no" in failures[1][1] and "daemon down" in failures[3][1] and "in time" in failures[6][1]


@contextlib.contextmanager
def listening():
    """A Unix socket that takes connections, as an up launcher's does; its path."""
    folder = tempfile.mkdtemp(dir="/tmp")  # a socket's path is short
    listener = socket.socket(socket.AF_UNIX)
    listener.bind(f"{folder}/launcher.sock")
    listener.listen()
    try:
        yield f"{folder}/launcher.sock"
    finally:
        listener.close()
        shutil.rmtree(folder)


async def test_a_launcher_is_up_only_while_its_socket_takes_connections_asked_every_2_s(monkeypatch):
    clock = [100.0]
    monkeypatch.setattr(local_module.time, "monotonic", lambda: clock[0])
    with listening() as path:
        client = DesktopLauncher(path)
        try:
            assert client.reachable()
            os.remove(path)
            with socket.socket(socket.AF_UNIX) as stale:  # stopped: its socket's file left, nothing listening
                stale.bind(path)
            assert client.reachable()  # the answer of 2 s ago
            clock[0] += 2
            assert not client.reachable()
        finally:
            await client.close()


async def test_a_launcher_with_no_socket_is_off():
    client = DesktopLauncher("/nonexistent/launcher.sock")
    try:
        assert not client.reachable()
        with pytest.raises(LauncherError) as failed:
            await client.start("a" * 32)
        assert failed.value.reason == "launcher_off"
    finally:
        await client.close()


# --- a host without room ---


async def test_a_host_without_room_refuses_a_new_start_but_finds_a_running_desktop_again(desktops, launcher, links):
    for id in ("running", "new"):
        await desktops.store.save("local", DesktopSpec(id, id.title(), "local", os="linux"))
    await desktops.connect("local", "running")
    launcher.full = True
    with pytest.raises(LauncherError, match="New did not start: .*1024 MiB") as refused:
        await desktops.connect("local", "new")
    assert refused.value.reason == "host_full"
    await desktops.connect("local", "running")
    assert ids(await desktops.connected()) == ["running"]


async def test_through_the_api_a_start_on_a_full_host_is_refused_with_its_reason(
    settings, monkeypatch, made, launcher, links,
):
    async with served(settings, monkeypatch, made, launcher, links) as api:
        id = (await api.post("/api/desktops", json={"kind": "local"}, headers=ALICE)).json()["id"]
        launcher.full = True
        refused = await api.post(f"/api/desktops/{id}/connect", headers=ALICE)
        assert (refused.status_code, refused.json()["reason"]) == (503, "host_full")
        assert set(refused.json()) == {"error", "reason"}


async def test_the_status_says_whether_local_computers_can_be_created(settings, monkeypatch, made, launcher, links):
    async with served(settings, monkeypatch, made, launcher, links) as api:
        assert (await api.get("/api/status", headers=ALICE)).json()["local_computers"] is True
        launcher.up = False
        assert (await api.get("/api/status", headers=ALICE)).json()["local_computers"] is False


async def test_a_local_computer_is_renamed_by_its_name_alone(settings, monkeypatch, made, launcher, links):
    async with served(settings, monkeypatch, made, launcher, links) as api:
        id = (await api.post("/api/desktops", json={"name": "Linux", "kind": "local"}, headers=ALICE)).json()["id"]
        renamed = await api.put(f"/api/desktops/{id}", json={"name": "Lab"}, headers=ALICE)
        assert (renamed.status_code, renamed.json()["kind"], renamed.json()["os"]) == (200, "local", "linux")
        added = await api.put("/api/desktops/office", json={"name": "Office", "address": "pc.example.test"},
                              headers=ALICE)
        assert (added.json()["kind"], added.json()["os"]) == ("rdp", "windows")  # a new one is a Windows PC
