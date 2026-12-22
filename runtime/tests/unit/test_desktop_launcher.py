"""The desktop launcher (desktop-launcher/server.py) with a fake docker command: the exact commands it runs, the keys it
refuses, changes one at a time, and a display folder locked once its own socket is there. No test runs docker; the
display sockets are Unix sockets in /tmp, which the no-network rule allows."""

import importlib.util
import io
import json
import os
import shutil
import socket
import subprocess
import tempfile
import threading
import time
from collections.abc import Callable
from pathlib import Path

import pytest

KEY = "ab" * 8
OTHER = "cd" * 8
STARTED = "2026-12-19T10:00:00.000000000Z"
STATE = ["container", "inspect", "--format", "{{.State.Running}} {{.State.StartedAt}}"]
IMAGE = ["image", "inspect", "--format", "{{.Id}}", "desktop:test"]
NETWORK = ["network", "inspect", "--format", '{{index .Options "com.docker.network.bridge.enable_icc"}}',
           "test_desktops"]
ON_FOLDER = [
    "run", "--rm", "--pull", "never", "--network", "none", "--read-only", "--user", "0:0",
    "--cap-drop", "ALL", "--cap-add", "CHOWN", "--cap-add", "DAC_OVERRIDE", "--cap-add", "FOWNER",
    "--security-opt", "no-new-privileges", "--memory", "64m", "--pids-limit", "16",
    "--mount", "type=volume,src=test_desktops,dst=/desktops",
    "--entrypoint", "sh", "desktop:test", "-c",
]
ON_FILES = [each.replace("src=test_desktops", "src=test_desktop-files") for each in ON_FOLDER]


def name(key: str) -> str:
    return f"test-desktop-{key}"


def volume_create(key: str) -> list[str]:
    return ["volume", "create", "--label", "computer-use.project=test", "--label", f"computer-use.desktop={key}",
            f"test_desktop-{key}-home"]


def run_desktop(key: str) -> list[str]:
    return [
        "run", "--detach", "--pull", "never", "--name", name(key),
        "--label", "computer-use.project=test", "--label", f"computer-use.desktop={key}",
        "--user", "0:0", "--cap-drop", "ALL", "--cap-add", "NET_ADMIN", "--cap-add", "SETUID", "--cap-add", "SETGID",
        "--cap-add", "SETPCAP", "--security-opt", "no-new-privileges",
        "--memory", "2g", "--memory-swap", "2g", "--cpu-shares", "256", "--pids-limit", "1024",
        "--oom-score-adj", "500", "--network", "test_desktops",
        "--mount", f"type=volume,src=test_desktops,dst=/tmp/.X11-unix,volume-subpath={key}",
        "--mount", f"type=volume,src=test_desktop-{key}-home,dst=/home/desktop",
        "--mount", f"type=volume,src=test_desktop-files,dst=/home/desktop/Shared,volume-subpath={key}",
        "desktop:test", "desktop-guard",
    ]


def done(code: int = 0, out: str = "", err: str = "") -> subprocess.CompletedProcess:
    return subprocess.CompletedProcess([], code, out, err)


class FakeDocker:
    """Answers docker commands like a host with the image and the network and no desktops; a started desktop opens its
    display at once, a socket in its folder open to all as Xvfb leaves it, which the launcher's scripts make afresh,
    lock (0755: the test's user stands for root) and clear. `answers` overrides by the command's leading words."""

    def __init__(self, desktops: Path, files: Path):
        self.desktops = desktops
        self.files = files  # the files volume
        self.calls: list[list[str]] = []
        self.running: set[str] = set()
        self.answers: dict[tuple, subprocess.CompletedProcess | Exception] = {}
        self.hold: threading.Event | None = None  # when set, `run --detach` waits for it
        self.stays_up = True
        self.display: str | None = "socket"  # what a started desktop leaves at X0: a socket, a link or nothing
        self.sockets: list[socket.socket] = []
        self.scripts: dict[str, Callable[[Path], None]] = {}  # the launcher's on_folder scripts, set by the fixture

    def __call__(self, *args: str, timeout: float = 0) -> subprocess.CompletedProcess:
        self.calls.append(list(args))
        for words, answer in self.answers.items():
            if tuple(args[:len(words)]) == words:
                if isinstance(answer, Exception):
                    raise answer
                return answer
        key = args[-1].removeprefix("test-desktop-")
        match args[:2]:
            case ("container", "inspect"):
                if key in self.running:
                    return done(out=f"true {STARTED}\n")
                return done(1, err=f"Error: No such container: {args[-1]}")
            case ("container", "stop"):
                if key not in self.running:
                    return done(1, err=f"Error response from daemon: No such container: {args[-1]}")
                self.running.discard(key)
            case ("network", "inspect"):
                return done(out="false\n")
            case ("run", "--rm"):
                volume = self.files if "type=volume,src=test_desktop-files,dst=/desktops" in args else self.desktops
                self.scripts[args[-2]](volume / Path(args[-1]).name)
            case ("run", "--detach"):
                if self.hold:
                    self.hold.wait(5)
                key = args[args.index("--name") + 1].removeprefix("test-desktop-")
                if self.stays_up:
                    self.running.add(key)
                self.open_display(key)
        return done()

    def open_display(self, key: str) -> None:
        folder = self.desktops / key
        folder.mkdir(exist_ok=True)
        folder.chmod(0o1777)
        if self.display == "socket":
            listener = socket.socket(socket.AF_UNIX)
            listener.bind(str(folder / "X0"))
            self.sockets.append(listener)
        elif self.display == "link":
            (self.desktops / "elsewhere").touch()
            (folder / "X0").symlink_to(self.desktops / "elsewhere")


@pytest.fixture
def launcher(monkeypatch):
    path = Path(__file__).parents[3] / "desktop-launcher" / "server.py"
    spec = importlib.util.spec_from_file_location("desktop_launcher_server", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    desktops = Path(tempfile.mkdtemp(prefix="desktops-", dir="/tmp"))  # a socket's path must be short
    files = desktops / "files"
    files.mkdir()
    fake = FakeDocker(desktops, files)
    meminfo = desktops / "meminfo"  # a host with room for desktops, unless a test says otherwise
    meminfo.write_text("MemTotal:       8000000 kB\nMemFree:  100 kB\nMemAvailable:   5000000 kB\n")
    for setting, value in {"docker": fake, "PROJECT": "test", "IMAGE": "desktop:test", "VOLUME": "test_desktops",
                           "FILES_VOLUME": "test_desktop-files", "FILES": files,
                           "NETWORK": "test_desktops", "DESKTOPS": desktops, "MEMINFO": meminfo, "DISK_FLOOR": 0}.items():
        monkeypatch.setattr(module, setting, value)
    fake.scripts = {
        module.PREPARE: lambda folder: (shutil.rmtree(folder, ignore_errors=True), folder.mkdir()),
        module.LOCK: lambda folder: folder.chmod(0o755),
        module.CLEAR: lambda folder: shutil.rmtree(folder, ignore_errors=True),
        module.SHARE: lambda folder: (folder.mkdir(exist_ok=True), folder.chmod(0o755)),
    }
    monkeypatch.setattr(module, "LOCKED_BY", os.getuid())
    module.fake = fake
    yield module
    for listener in fake.sockets:
        listener.close()
    shutil.rmtree(desktops)


def post(launcher, path: str, body) -> tuple[int, dict]:
    return launcher.answer("POST", path, json.dumps(body).encode())


def test_a_start_runs_the_desktop_with_fixed_limits_and_locks_its_display_folder_once_open(launcher):
    assert post(launcher, "/start", {"key": KEY}) == (200, {"key": KEY, "started_at": STARTED})
    assert launcher.fake.calls == [
        [*STATE, name(KEY)],
        IMAGE,
        NETWORK,
        volume_create(KEY),
        [*ON_FOLDER, launcher.PREPARE, f"/desktops/{KEY}"],
        [*ON_FILES, launcher.SHARE, f"/desktops/{KEY}"],
        run_desktop(KEY),
        [*STATE, name(KEY)],
        [*ON_FOLDER, launcher.LOCK, f"/desktops/{KEY}"],
    ]


def test_the_network_is_made_once_with_containers_kept_apart_and_a_laxer_one_refused(launcher):
    launcher.fake.answers[("network", "inspect")] = done(1, err="Error response from daemon: network test_desktops not found")
    assert post(launcher, "/start", {"key": KEY})[0] == 200
    assert ["network", "create", "--driver", "bridge", "--opt", "com.docker.network.bridge.enable_icc=false",
            "--label", "computer-use.project=test", "test_desktops"] in launcher.fake.calls
    launcher.fake.answers[("network", "inspect")] = done(out="\n")  # made by hand, icc on
    status, body = post(launcher, "/start", {"key": OTHER})
    assert (status, body["code"]) == (500, "docker") and "reach each other" in body["error"]
    assert run_desktop(OTHER) not in launcher.fake.calls


def test_a_running_desktop_is_left_as_it_is_whatever_the_host_has_left(launcher):
    launcher.fake.running.add(KEY)
    launcher.fake.open_display(KEY)
    launcher.fake.scripts[launcher.LOCK](launcher.DESKTOPS / KEY)
    launcher.MEMINFO.write_text("MemAvailable: 1 kB\n")
    assert post(launcher, "/start", {"key": KEY}) == (200, {"key": KEY, "started_at": STARTED})
    assert launcher.fake.calls == [[*STATE, name(KEY)]]


def test_a_container_that_ended_is_made_again(launcher):
    launcher.fake.answers[("container", "inspect")] = done(out=f"false {STARTED}\n")
    opens = launcher.fake.open_display

    def comes_up(key):
        opens(key)
        launcher.fake.answers[("container", "inspect")] = done(out=f"true {STARTED}\n")

    launcher.fake.open_display = comes_up
    assert post(launcher, "/start", {"key": KEY})[0] == 200
    assert launcher.fake.calls == [
        [*STATE, name(KEY)],
        ["container", "rm", "--force", name(KEY)],
        IMAGE,
        NETWORK,
        volume_create(KEY),
        [*ON_FOLDER, launcher.PREPARE, f"/desktops/{KEY}"],
        [*ON_FILES, launcher.SHARE, f"/desktops/{KEY}"],
        run_desktop(KEY),
        [*STATE, name(KEY)],
        [*ON_FOLDER, launcher.LOCK, f"/desktops/{KEY}"],
    ]


def test_a_running_desktop_whose_display_folder_was_never_locked_is_made_again(launcher):
    """A start cut short, by a docker command that hung or the launcher restarting, left the desktop's own folder."""
    launcher.fake.running.add(KEY)
    launcher.fake.open_display(KEY)
    assert post(launcher, "/start", {"key": KEY}) == (200, {"key": KEY, "started_at": STARTED})
    assert launcher.fake.calls[:2] == [[*STATE, name(KEY)], ["container", "rm", "--force", name(KEY)]]
    assert launcher.fake.calls[-3:] == [run_desktop(KEY), [*STATE, name(KEY)], [*ON_FOLDER, launcher.LOCK, f"/desktops/{KEY}"]]
    assert launcher.locked(KEY)


@pytest.mark.parametrize("hangs", [("run", "--detach"), (*ON_FOLDER, "LOCK")])
def test_a_start_whose_docker_command_hangs_removes_the_desktop_and_clears_its_folder(launcher, hangs):
    hangs = tuple(launcher.LOCK if each == "LOCK" else each for each in hangs)
    launcher.fake.answers[hangs] = subprocess.TimeoutExpired(["docker", hangs[0]], 60)
    launcher.fake.answers[("container", "logs")] = done()
    status, body = post(launcher, "/start", {"key": KEY})
    assert (status, body["code"], body["error"]) == (500, "start_failed", f"docker {hangs[0]} took over 60 s")
    assert launcher.fake.calls[-2:] == [
        ["container", "rm", "--force", name(KEY)], [*ON_FOLDER, launcher.CLEAR, f"/desktops/{KEY}"]]
    assert not (launcher.DESKTOPS / KEY).exists()


@pytest.mark.parametrize("key", [
    None, 12, "", "0123456789ABCDEF", "0123456789abcde", "0" * 65, "0123456789abcdeg", "../0123456789abcdef",
    "0123456789abcdef\n", "0123456789abcdef --privileged", ["0123456789abcdef"],
])
def test_anything_but_a_lowercase_hex_key_is_refused_before_docker_runs(launcher, key):
    for path in ("/start", "/stop", "/remove"):
        status, body = post(launcher, path, {"key": key})
        assert (status, body["code"]) == (400, "invalid")
    assert launcher.fake.calls == []


def test_a_missing_image_fails_the_start_saying_how_to_get_it_and_nothing_runs(launcher):
    launcher.fake.answers[("image", "inspect")] = done(1, err="Error: No such image: desktop:test")
    status, body = post(launcher, "/start", {"key": KEY})
    assert (status, body["code"]) == (500, "start_failed") and "docker compose pull" in body["error"]
    assert launcher.fake.calls == [[*STATE, name(KEY)], IMAGE]


def test_a_desktop_that_stops_while_starting_fails_with_its_log_and_is_removed(launcher):
    launcher.fake.stays_up = False
    launcher.fake.answers[("container", "logs")] = done(err="Xvfb: cannot open display\n")
    status, body = post(launcher, "/start", {"key": KEY})
    assert (status, body["code"], body["log"]) == (500, "start_failed", "Xvfb: cannot open display")
    assert launcher.fake.calls[-2:] == [
        ["container", "rm", "--force", name(KEY)], [*ON_FOLDER, launcher.CLEAR, f"/desktops/{KEY}"]]


@pytest.mark.parametrize("display", [None, "link"])
def test_a_desktop_that_never_opens_its_own_display_fails_in_time(launcher, monkeypatch, display):
    monkeypatch.setattr(launcher, "DISPLAY_SECONDS", 0.3)
    launcher.fake.display = display
    launcher.fake.answers[("container", "logs")] = done(out="still waiting\n")
    started = time.monotonic()
    status, body = post(launcher, "/start", {"key": KEY})
    assert (status, body["code"], body["log"]) == (500, "start_failed", "still waiting")
    assert time.monotonic() - started < 2
    assert [*ON_FOLDER, launcher.LOCK, f"/desktops/{KEY}"] not in launcher.fake.calls
    # The folder goes with the desktop, and with it any link the desktop left at X0.
    assert launcher.fake.calls[-2:] == [
        ["container", "rm", "--force", name(KEY)], [*ON_FOLDER, launcher.CLEAR, f"/desktops/{KEY}"]]


def test_a_display_folder_that_cannot_be_locked_fails_the_start(launcher):
    launcher.fake.answers[(*ON_FOLDER, launcher.LOCK)] = done(1)
    launcher.fake.answers[("container", "logs")] = done()
    status, body = post(launcher, "/start", {"key": KEY})
    assert (status, body["code"]) == (500, "start_failed") and "could not be locked" in body["error"]
    assert launcher.fake.calls[-2:] == [
        ["container", "rm", "--force", name(KEY)], [*ON_FOLDER, launcher.CLEAR, f"/desktops/{KEY}"]]


def test_changes_run_one_at_a_time(launcher):
    launcher.fake.hold = threading.Event()
    first = threading.Thread(target=post, args=(launcher, "/start", {"key": KEY}))
    first.start()
    while not any(call[:2] == ["run", "--detach"] for call in launcher.fake.calls):
        time.sleep(0.01)
    others = [threading.Thread(target=post, args=(launcher, path, {"key": OTHER})) for path in ("/start", "/stop", "/remove")]
    for thread in others:
        thread.start()
    time.sleep(0.2)
    calls = launcher.fake.calls
    assert not any(any(OTHER in word for word in call) for call in calls)  # all wait for the first
    launcher.fake.hold.set()
    for thread in [first, *others]:
        thread.join(5)
    first_done = max(i for i, call in enumerate(calls) if any(KEY in word for word in call))
    assert all(i > first_done for i, call in enumerate(calls) if any(OTHER in word for word in call))


def test_stop_removes_the_container_and_keeps_the_rest(launcher):
    launcher.fake.running.add(KEY)
    assert post(launcher, "/stop", {"key": KEY}) == (200, {"stopped": True})
    assert launcher.fake.calls == [
        ["container", "stop", "--time", "10", name(KEY)],
        ["container", "rm", "--force", name(KEY)],
    ]
    assert post(launcher, "/stop", {"key": KEY}) == (200, {"stopped": False})


def test_remove_takes_the_container_the_home_and_the_folders(launcher):
    launcher.fake.running.add(KEY)
    (launcher.FILES / KEY).mkdir()
    assert post(launcher, "/remove", {"key": KEY}) == (200, {"removed": True})
    assert launcher.fake.calls[3:] == [
        ["volume", "rm", f"test_desktop-{KEY}-home"],
        [*ON_FILES, launcher.CLEAR, f"/desktops/{KEY}"],
        [*ON_FOLDER, launcher.CLEAR, f"/desktops/{KEY}"],
    ]
    assert not (launcher.FILES / KEY).exists()
    launcher.fake.answers[("volume", "rm")] = done(1, err="Error response from daemon: get x: no such volume")
    assert post(launcher, "/remove", {"key": KEY}) == (200, {"removed": True})  # already gone


def test_remove_without_the_image_still_takes_the_container_and_the_home(launcher):
    launcher.fake.running.add(KEY)
    launcher.fake.answers[("image", "inspect")] = done(1, err="Error: No such image: desktop:test")
    assert post(launcher, "/remove", {"key": KEY}) == (200, {"removed": True})
    assert launcher.fake.calls == [
        IMAGE,
        ["container", "stop", "--time", "10", name(KEY)],
        ["container", "rm", "--force", name(KEY)],
        ["volume", "rm", f"test_desktop-{KEY}-home"],
    ]


def test_remove_without_the_image_keeps_everything_while_the_user_has_shared_files(launcher):
    launcher.fake.running.add(KEY)
    (launcher.FILES / KEY).mkdir()
    launcher.fake.answers[("image", "inspect")] = done(1, err="Error: No such image: desktop:test")
    status, body = post(launcher, "/remove", {"key": KEY})
    assert (status, body["code"]) == (500, "docker") and "shared files" in body["error"]
    assert launcher.fake.calls == [IMAGE] and KEY in launcher.fake.running


def test_a_docker_command_that_fails_or_hangs_is_reported_as_such(launcher):
    launcher.fake.answers[("volume", "create")] = done(1, err="Error response from daemon: disk full")
    assert post(launcher, "/start", {"key": KEY}) == (500, {"error": "Error response from daemon: disk full", "code": "docker"})
    launcher.fake.answers[("container", "stop")] = subprocess.TimeoutExpired(["docker"], 70)
    status, body = post(launcher, "/stop", {"key": KEY})
    assert (status, body["code"]) == (500, "docker")


def test_requests_outside_the_api_are_refused(launcher):
    assert launcher.answer("GET", "/start", b"")[0] == 404
    assert launcher.answer("POST", "/list", b"")[0] == 404
    assert launcher.answer("POST", "/capacity", b"")[0] == 404
    for body in (b"not json", b"[1]", b"\xff\xfe"):
        assert launcher.answer("POST", "/start", body)[0] == 400
    assert launcher.fake.calls == []


def handled(launcher, length: str | None, body: bytes = b"") -> tuple[int, dict]:
    """What the HTTP handler writes back for a POST /stop with this Content-Length."""
    handler = launcher.Handler.__new__(launcher.Handler)
    handler.headers = {} if length is None else {"Content-Length": length}
    handler.path, handler.command, handler.requestline, handler.request_version = "/stop", "POST", "", "HTTP/1.1"
    handler.rfile, handler.wfile = io.BytesIO(body), io.BytesIO()
    handler.do_POST()
    head, _, reply = handler.wfile.getvalue().partition(b"\r\n\r\n")
    return int(head.split()[1]), json.loads(reply)


def test_the_handler_refuses_a_body_too_large_or_a_length_that_is_no_number(launcher):
    body = json.dumps({"key": KEY}).encode()
    assert handled(launcher, str(len(body)), body) == (200, {"stopped": False})
    assert handled(launcher, str(launcher.MAX_BODY + 1))[0] == 413
    for length in ("-1", "abc", "1e3", "٣"):
        assert handled(launcher, length) == (400, {"error": "Content-Length must be a number of bytes", "code": "invalid"})
    assert handled(launcher, None)[0] == 400  # no body: no key
    assert launcher.fake.calls == [["container", "stop", "--time", "10", name(KEY)]]


# --- room for one more desktop ---

GIB = 1024**3


def disk(free: int) -> os.statvfs_result:
    return os.statvfs_result((4096, 4096, 10**9, 0, free // 4096, 10**6, 10**6, 10**6, 0, 255))


@pytest.mark.parametrize(("available_kb", "free", "said"), [
    (4 * 1024**2, 10 * GIB, ""),  # room
    (2 * 1024**2, 2 * GIB, ""),  # just enough of both
    (2 * 1024**2 - 1, 10 * GIB, "2047 MiB of memory available"),
    (4 * 1024**2, 2 * GIB - 4096, "2047 MiB of disk free"),
    (1024**2, GIB, "1024 MiB of memory available"),  # memory first
])
def test_the_host_has_room_while_memory_available_and_disk_free_both_hold_2_gib(launcher, monkeypatch, available_kb,
                                                                                 free, said):
    monkeypatch.setattr(launcher, "DISK_FLOOR", 2 * GIB)
    meminfo = f"MemTotal:       8000000 kB\nMemFree:          100 kB\nMemAvailable:   {available_kb} kB\n"
    why = launcher.full(meminfo, disk(free))
    assert (said in why) if said else why == ""


def test_a_host_without_room_starts_no_new_desktop(launcher):
    launcher.MEMINFO.write_text("MemTotal: 8000000 kB\nMemAvailable: 1048576 kB\n")
    status, body = post(launcher, "/start", {"key": KEY})
    assert (status, body["code"]) == (500, "host_full") and "1024 MiB of memory available" in body["error"]
    assert launcher.fake.calls == [[*STATE, name(KEY)], IMAGE]


def test_a_desktops_guard_passes_loopback_and_dns_then_refuses_every_private_and_special_range():
    guard = (Path(__file__).parents[2] / "linux-desktop" / "guard.sh").read_text()
    rules = [line.strip() for line in guard[guard.index("table inet guard"):guard.index("\nEOF")].splitlines()]
    passed = [n for n, rule in enumerate(rules) if rule.endswith(" accept")]
    refused = [n for n, rule in enumerate(rules) if " reject " in rule]
    assert passed and refused and max(passed) < min(refused)
    assert 'oifname "lo" accept' in rules and "meta l4proto { tcp, udp } th dport 53 accept" in rules
    ranges = " ".join(rules[n] for n in refused)
    for each in ("0.0.0.0/8", "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "100.64.0.0/10", "169.254.0.0/16",
                 "192.0.0.0/24", "198.18.0.0/15", "224.0.0.0/4", "240.0.0.0/4", "168.63.129.16", "64:ff9b::/96",
                 "fc00::/7", "fe80::/10"):
        assert each in ranges
