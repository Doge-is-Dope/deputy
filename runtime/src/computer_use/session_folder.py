"""A connected desktop's session folder, as every process finds it (desktops.py): desktop.json ({spec, started}), whose
modification time stamps the session, and display, the X display (":N") it is reached on. An RDP session's process
writes its display and keeps its own files there too (rdp-session.sh)."""

import json
from dataclasses import asdict, dataclass
from pathlib import Path

from computer_use.storage.desktops import DesktopSpec

SPEC_FILE = "desktop.json"
DISPLAY_FILE = "display"


@dataclass(frozen=True)
class Session:
    folder: Path
    spec: DesktopSpec
    started: str  # when the desktop started, if known
    display: str
    stamp: int  # desktop.json's modification time, in ns: a new one is a new session


def write(folder: Path, spec: DesktopSpec, started: str = "", display: str = "") -> None:
    """Writes the display if known, then desktop.json, last, since it marks a new session."""
    folder.mkdir(parents=True, exist_ok=True)
    if display:
        (folder / DISPLAY_FILE).write_text(display, encoding="utf-8")
    (folder / SPEC_FILE).write_text(json.dumps({"spec": asdict(spec), "started": started}), encoding="utf-8")


def read(folder: Path) -> Session | None:
    """The session; None while half written, or if another version left it."""
    try:
        stamp = (folder / SPEC_FILE).stat().st_mtime_ns
        data = json.loads((folder / SPEC_FILE).read_text(encoding="utf-8"))
        display = (folder / DISPLAY_FILE).read_text(encoding="utf-8").strip()
        return Session(folder, DesktopSpec(**data["spec"]), str(data.get("started", "")), display, stamp)
    except (OSError, ValueError, KeyError, TypeError):
        return None
