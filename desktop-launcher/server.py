"""Starts, stops and removes the Linux desktops of this host: the only service with the Docker socket.

A desktop is a container of the desktop image named by a key the runtime makes, 16 to 64 lowercase hex digits.
Everything else is fixed here: the image, the limits, the network (a bridge whose containers cannot reach each other),
the home (a volume of its own, kept until the desktop is removed), the display, :0, whose socket folder is the
desktop's own subfolder of the desktops volume, and ~/Shared, the desktop's own subfolder of the files volume, root's,
where the runtime keeps a folder per conversation for files passing to and from it. The runtime mounts both volumes
whole. Once the display is open its folder becomes root's, so the desktop cannot swap its socket for a link elsewhere.
The containers' labels are the only state. The runtime uses HTTP over SOCKET, in a volume only the two share. Desktops
outlive `docker compose down`; compose.yaml says how to remove them.

POST /start  {key}  -> {key, started_at}; starts the desktop unless it runs with its display folder locked
POST /stop   {key}  -> {stopped}; the container goes, the home and the folders stay
POST /remove {key}  -> {removed: true}; the container, the home and the folders

Changes run one at a time. A start takes at most DISPLAY_SECONDS and a few seconds of docker commands, about 45 s, after
waiting for the change before it. Errors return {error, code}: 400 with invalid; else 500 with start_failed (with `log`,
the desktop's last lines when it ran), host_full (a new desktop would leave the host under MEMORY_FLOOR of available
memory or DISK_FLOOR of free disk) or docker.
"""

import contextlib
import json
import os
import re
import socketserver
import stat
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from typing import NoReturn

SOCKET = os.environ.get("SOCKET", "/run/desktop-launcher/launcher.sock")
# The compose project's name: in every name and label, so two stacks on one host keep apart.
PROJECT = os.environ.get("PROJECT", "")
IMAGE = os.environ.get("IMAGE", "computer-use-linux-desktop:local")
VOLUME = os.environ.get("DESKTOPS_VOLUME", f"{PROJECT}_desktops")  # holds each desktop's display folder
DESKTOPS = Path("/desktops")  # where that volume is mounted here, read-only
FILES_VOLUME = os.environ.get("FILES_VOLUME", f"{PROJECT}_desktop-files")  # holds each desktop's ~/Shared
FILES = Path("/desktop-files")  # where that volume is mounted here, read-only
SHARED = "/home/desktop/Shared"
MEMINFO = Path("/proc/meminfo")
NETWORK = f"{PROJECT}_desktops"
LABEL = "computer-use"
KEY = re.compile(r"[0-9a-f]{16,64}")
DISPLAY_SECONDS = 30  # the longest a desktop may take to open its display
STOP_SECONDS = 10  # what a desktop has to close its apps before it is killed
COMMAND_SECONDS = 60
MAX_BODY = 64 * 1024
GIB = 1024**3
# A new desktop starts only while the host has this much memory available (swap never counts) and disk free under the
# desktops' volume: below either, the host's other services, the database first, would run short before the desktops.
MEMORY_FLOOR = 2 * GIB
DISK_FLOOR = 2 * GIB
# The display folder's scripts (on_folder): a clean folder of the desktop's user before it starts; once the display is
# open, root's folder holding the display's own socket, not a link: taken from the desktop first, so it changes nothing
# after the check, and else cleared, so no root's folder ever holds a link the desktop made; gone after a failed start.
PREPARE = 'rm -rf "$0" && mkdir "$0" && chown 1000:1000 "$0"'
LOCK = 'chown 0:0 "$0" && chmod 755 "$0" && [ -S "$0/X0" ] && [ ! -L "$0/X0" ] || { rm -rf "$0"; exit 1; }'
LOCKED_BY = 0  # whose a locked display folder is (LOCK)
CLEAR = 'rm -rf "$0"'
# The shared folder's: root's, which the desktop can read but not change, so the conversations' folders in it (the
# desktop user's, made by the runtime) stay where the runtime made them. Kept across starts, with the files.
SHARE = 'mkdir -p "$0" && chown 0:0 "$0" && chmod 755 "$0"'

lock = threading.Lock()


class Refused(ValueError):
    """A request the launcher will not carry out."""


class Failed(Exception):
    """A change that did not happen; `code` says why to the runtime."""

    def __init__(self, code: str, message: str, log: str = ""):
        super().__init__(message)
        self.code = code
        self.log = log


def docker(*args: str, timeout: float = COMMAND_SECONDS) -> subprocess.CompletedProcess:
    """The docker command with these arguments, never through a shell."""
    return subprocess.run(["docker", *args], capture_output=True, text=True, timeout=timeout)


def must(*args: str, timeout: float = COMMAND_SECONDS) -> str:
    """The docker command's output; Failed when it fails."""
    result = docker(*args, timeout=timeout)
    if result.returncode:
        raise Failed("docker", result.stderr.strip() or f"docker {args[0]} {args[1]} failed")
    return result.stdout


def missing(result: subprocess.CompletedProcess) -> bool:
    """Whether a failed docker command failed for want of what it was given."""
    return result.returncode != 0 and ("no such" in result.stderr.lower() or "not found" in result.stderr)


def checked(key) -> str:
    if not isinstance(key, str) or not KEY.fullmatch(key):
        raise Refused("key must be 16 to 64 lowercase hex digits")
    return key


def container(key: str) -> str:
    return f"{PROJECT}-desktop-{key}"


def home(key: str) -> str:
    return f"{PROJECT}_desktop-{key}-home"


def labels(key: str | None = None) -> list[str]:
    args = ["--label", f"{LABEL}.project={PROJECT}"]
    return args + ["--label", f"{LABEL}.desktop={key}"] if key else args


def state(key: str) -> tuple[bool, str] | None:
    """Whether the desktop's container runs, and since when; None when it has none."""
    result = docker("container", "inspect", "--format", "{{.State.Running}} {{.State.StartedAt}}", container(key))
    if missing(result):
        return None
    if result.returncode:
        raise Failed("docker", result.stderr.strip())
    running, started = result.stdout.split()
    return running == "true", started


def image_there() -> bool:
    return docker("image", "inspect", "--format", "{{.Id}}", IMAGE).returncode == 0


def on_folder(key: str, script: str, volume: str | None = None) -> None:
    """Run a shell script on the desktop's folder ($0) of `volume`, its display folder by default, as root, in a
    container of the desktop image with only that volume, no network, and of root's powers only those over files it
    does not own: the display folder is the desktop user's while it starts, and its display makes it sticky."""
    must(
        "run", "--rm", "--pull", "never", "--network", "none", "--read-only", "--user", "0:0",
        "--cap-drop", "ALL", "--cap-add", "CHOWN", "--cap-add", "DAC_OVERRIDE", "--cap-add", "FOWNER",
        "--security-opt", "no-new-privileges", "--memory", "64m", "--pids-limit", "16",
        "--mount", f"type=volume,src={volume or VOLUME},dst=/desktops",
        "--entrypoint", "sh", IMAGE, "-c", script, f"/desktops/{key}",
    )


def network() -> None:
    """Make the desktops' network unless it is there; refuse one whose containers can reach each other."""
    result = docker("network", "inspect", "--format", '{{index .Options "com.docker.network.bridge.enable_icc"}}',
                    NETWORK)
    if missing(result):
        must("network", "create", "--driver", "bridge", "--opt", "com.docker.network.bridge.enable_icc=false",
             *labels(), NETWORK)
    elif result.returncode:
        raise Failed("docker", result.stderr.strip())
    elif result.stdout.strip() != "false":
        raise Failed("docker", f"the network {NETWORK} lets containers reach each other: remove it to have it made again")


def full(meminfo: str, disk: os.statvfs_result) -> str:
    """Why the host has no room for another desktop, from /proc/meminfo's text and the desktops' volume's statvfs; ""
    when it has."""
    memory = dict(line.split(":", 1) for line in meminfo.splitlines() if ":" in line)
    available = int(memory["MemAvailable"].split()[0]) * 1024  # in kB
    if available < MEMORY_FLOOR:
        return f"the host has {available // 1024**2} MiB of memory available; a new desktop needs {MEMORY_FLOOR // GIB} GiB"
    if (free := disk.f_bavail * disk.f_frsize) < DISK_FLOOR:
        return f"the host has {free // 1024**2} MiB of disk free; a new desktop needs {DISK_FLOOR // GIB} GiB"
    return ""


def start(key) -> dict:
    """Start the desktop unless it runs; reply once its display is open."""
    key = checked(key)
    with lock:
        now = state(key)
        if now and now[0] and locked(key):
            return {"key": key, "started_at": now[1]}
        # A container that ended, or one whose start was cut short (a docker command that hung, a launcher restarted)
        # before its display folder was locked: made again, as the desktop may have swapped its socket meanwhile.
        if now:
            must("container", "rm", "--force", container(key))
        if not image_there():
            raise Failed("start_failed", f"the desktop image {IMAGE} is not on this host: docker compose pull, or "
                                         "docker compose build from a clone")
        if why := full(MEMINFO.read_text(), os.statvfs(DESKTOPS)):  # inside the lock, so one started just before counts
            raise Failed("host_full", why)
        network()
        must("volume", "create", *labels(key), home(key))  # kept when there
        on_folder(key, PREPARE)
        on_folder(key, SHARE, FILES_VOLUME)
        try:
            return {"key": key, "started_at": run(key)}
        except subprocess.TimeoutExpired as error:
            discard(key, f"{' '.join(error.cmd[:2])} took over {error.timeout:.0f} s")


def run(key: str) -> str:
    """Run the desktop's container; when it started, once its display is open and its folder locked (opened)."""
    must(
        "run", "--detach", "--pull", "never", "--name", container(key), *labels(key),
        # Root with only what the image's guard needs as it starts: its network rules, which keep the desktop off
        # private addresses, the switch to uid 1000 and the drop of every capability for good. Its own init,
        # not --init's, which would stay root with these for the desktop's life.
        "--user", "0:0", "--cap-drop", "ALL", "--cap-add", "NET_ADMIN", "--cap-add", "SETUID", "--cap-add", "SETGID",
        "--cap-add", "SETPCAP", "--security-opt", "no-new-privileges",
        # No swap, a small share of the CPU when others want it, and the first to go when memory runs out; threads
        # for twenty or so browser tabs, which 2 GB holds.
        "--memory", "2g", "--memory-swap", "2g", "--cpu-shares", "256", "--pids-limit", "1024",
        "--oom-score-adj", "500", "--network", NETWORK,
        "--mount", f"type=volume,src={VOLUME},dst=/tmp/.X11-unix,volume-subpath={key}",
        "--mount", f"type=volume,src={home(key)},dst=/home/desktop",
        "--mount", f"type=volume,src={FILES_VOLUME},dst={SHARED},volume-subpath={key}",
        IMAGE, "desktop-guard",  # named, so an image without it fails to start rather than run as root
    )
    return opened(key)


def display_open(key: str) -> bool:
    """Whether the desktop's display socket is there, itself and not a link."""
    with contextlib.suppress(OSError):
        return stat.S_ISSOCK(os.lstat(DESKTOPS / key / "X0").st_mode)
    return False


def locked(key: str) -> bool:
    """Whether the desktop's display folder is locked, as opened() leaves it: root's, 0755, its display's socket in it."""
    with contextlib.suppress(OSError):
        folder = os.lstat(DESKTOPS / key)
        return stat.S_ISDIR(folder.st_mode) and folder.st_uid == LOCKED_BY and stat.S_IMODE(folder.st_mode) == 0o755 \
            and display_open(key)
    return False


def opened(key: str) -> str:
    """When the desktop started, once its display is open and its folder locked; Failed, the container removed, when it
    stops, takes longer than DISPLAY_SECONDS or left anything but its socket at X0."""
    deadline = time.monotonic() + DISPLAY_SECONDS
    while True:
        try:
            now = state(key)
        except Failed as error:  # not left running unlocked
            discard(key, f"the desktop's state could not be read: {error}")
        if not now or not now[0]:
            reason = "the desktop stopped while starting"
        elif display_open(key):
            try:
                on_folder(key, LOCK)
                return now[1]
            except Failed as error:
                reason = f"the desktop's display folder could not be locked: {error}"
        elif time.monotonic() > deadline:
            reason = f"the desktop did not open its display in {DISPLAY_SECONDS} s"
        else:
            time.sleep(0.2)
            continue
        discard(key, reason)


def discard(key: str, reason: str) -> NoReturn:
    """Remove a desktop whose start failed, and its display folder: Failed with why and its last lines."""
    logs = docker("container", "logs", "--tail", "20", container(key))
    docker("container", "rm", "--force", container(key))
    with contextlib.suppress(Failed):  # the desktop's own folder: anything it left there goes with it
        on_folder(key, CLEAR)
    raise Failed("start_failed", reason, (logs.stdout + logs.stderr).strip())


def halt(key: str) -> bool:
    """Stop and remove the desktop's container; False when it has none."""
    result = docker("container", "stop", "--time", str(STOP_SECONDS), container(key), timeout=STOP_SECONDS + COMMAND_SECONDS)
    if missing(result):
        return False
    if result.returncode:
        raise Failed("docker", result.stderr.strip())
    must("container", "rm", "--force", container(key))
    return True


def stop(key) -> dict:
    key = checked(key)
    with lock:
        return {"stopped": halt(key)}


def remove(key) -> dict:
    """The container, the home and the folders. Without the desktop image, which clears them, the display folder stays:
    it holds only a dead socket, and a start under the same key would clear it; a shared folder, which holds the user's
    files, fails the removal instead, before anything goes."""
    key = checked(key)
    with lock:
        image = image_there()
        if not image and (FILES / key).exists():
            raise Failed("docker", f"the desktop image {IMAGE} is not on this host, and the desktop's shared files can "
                                   "be removed only with it: docker compose pull, or docker compose build from a clone")
        halt(key)
        result = docker("volume", "rm", home(key))
        if result.returncode and not missing(result):
            raise Failed("docker", result.stderr.strip())
        if image:
            on_folder(key, CLEAR, FILES_VOLUME)
            on_folder(key, CLEAR)
        return {"removed": True}


def answer(method: str, path: str, body: bytes) -> tuple[int, dict]:
    """A request's status and JSON reply."""
    routes = {
        ("POST", "/start"): lambda request: start(request.get("key")),
        ("POST", "/stop"): lambda request: stop(request.get("key")),
        ("POST", "/remove"): lambda request: remove(request.get("key")),
    }
    route = routes.get((method, path))
    if route is None:
        return 404, {"error": "not found", "code": "invalid"}
    try:
        request = json.loads(body or b"{}")
    except ValueError:
        return 400, {"error": "the request must be JSON", "code": "invalid"}
    if not isinstance(request, dict):
        return 400, {"error": "the request must be a JSON object", "code": "invalid"}
    try:
        return 200, route(request)
    except Refused as error:
        return 400, {"error": str(error), "code": "invalid"}
    except Failed as error:
        print(f"{path}: {error.code}: {error}", file=sys.stderr, flush=True)
        return 500, {"error": str(error), "code": error.code, **({"log": error.log} if error.log else {})}
    except (OSError, subprocess.TimeoutExpired, ValueError, KeyError) as error:  # as an answer docker never gives
        print(f"{path}: {error!r}", file=sys.stderr, flush=True)
        return 500, {"error": str(error), "code": "docker"}


class Handler(BaseHTTPRequestHandler):
    def _reply(self, method: str) -> None:
        length = self.headers.get("Content-Length") or "0"
        if not (length.isascii() and length.isdigit()):
            status, body = 400, {"error": "Content-Length must be a number of bytes", "code": "invalid"}
        elif int(length) > MAX_BODY:
            status, body = 413, {"error": f"the request is over {MAX_BODY} bytes", "code": "invalid"}
        else:
            status, body = answer(method, self.path, self.rfile.read(int(length)))
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self) -> None:
        self._reply("POST")

    def log_message(self, format, *args) -> None:  # requests are the runtime's to log; failures are printed above
        pass


class UnixHTTPServer(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    daemon_threads = True


def main() -> None:
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", PROJECT):
        sys.exit("PROJECT must be the compose project's name")
    Path(SOCKET).unlink(missing_ok=True)  # left by the last start
    UnixHTTPServer(SOCKET, Handler).serve_forever()


if __name__ == "__main__":
    main()
