"""Picks each port's adapter from the settings; the only module that knows every adapter (they import the ports)."""

from pathlib import Path
from typing import NamedTuple

from computer_use.computers import Computer
from computer_use.local_desktops import DesktopLauncher, LocalDesktops
from computer_use.computers.rdp import RdpComputer
from computer_use.computers.x11 import X11Computer
from computer_use.config import Settings
from computer_use.desktop.control import Control
from computer_use.desktop.decisions import DecisionsJudge
from computer_use.desktop.judge import ScreenJudge
from computer_use.files.local import LocalFileStore
from computer_use.memory import MemoryStore
from computer_use.native.lease import Lease
from computer_use.native.mcp import Connection, McpChannel, https
from computer_use.memory.files import FileMemoryStore
from computer_use.memory.mongo import INDEXES as MEMORY_INDEXES, MongoMemoryStore
from computer_use.sandbox import CodeRunner
from computer_use.sandbox.http import HttpCodeRunner
from computer_use.storage import ProjectStore, RunStore
from computer_use.desktops import Desktops
from computer_use.storage.desktops import DesktopSpec, DesktopStore, Sealer, Secrets
from computer_use.storage.files import FileDesktopStore, FileProjectStore, FileRunStore
from computer_use.storage.mongo import INDEXES as RUN_INDEXES, MongoDesktopStore, MongoProjectStore, MongoRunStore, connect


def build_computer(spec: DesktopSpec, folder: Path) -> Computer:
    """Builds a connected desktop's Computer from its session folder (desktops.py)."""
    display = (folder / "display").read_text(encoding="utf-8").strip()
    match spec.kind:
        case "rdp":
            return RdpComputer(display, folder / "keyboard")
        case "local":
            return X11Computer(display)
        case other:
            raise ValueError(f"no computer for {other}")


def build_code_runner(settings: Settings) -> CodeRunner | None:
    """None when no code runner is set; then the coding agent is not offered."""
    return HttpCodeRunner(settings.code_runner_url) if settings.code_runner_url else None


def build_screen_judge(settings: Settings) -> ScreenJudge | None:
    """None without an OpenAI key; then press_while is not offered."""
    key = settings.openai_api_key
    return DecisionsJudge(key.get_secret_value()) if key else None


def build_desktops(settings: Settings, store: DesktopStore) -> Desktops:
    """Connects saved desktops as tasks need them; a Windows Tools host adds run_command and the browser tools. Local
    computers only with a desktop launcher."""

    def tools(secrets: Secrets, control: Control) -> Lease | None:
        if not secrets.tools_url:
            return None
        return Lease(McpChannel(*https(Connection.from_url(secrets.tools_url))), control)

    local = None
    if settings.desktop_launcher:
        launcher = DesktopLauncher(settings.desktop_launcher)
        local = LocalDesktops(launcher, settings.sessions_dir)
    return Desktops(settings.sessions_dir, settings.data_dir / "desktops", store, build_computer, tools, local=local)


class Stores(NamedTuple):
    """The run store owns the shared file store and closes the database after draining pending writes."""

    runs: RunStore
    projects: ProjectStore
    memory: MemoryStore
    desktops: DesktopStore


def build_stores(settings: Settings) -> Stores:
    """Runs, projects, memories and saved desktops in one database; secrets sealed with CU_SECRET_KEY if set."""
    sealer = Sealer(settings.secret_key.get_secret_value()) if settings.secret_key else None
    data_dir = settings.data_dir
    files = LocalFileStore(data_dir)
    match settings.database:
        case None:
            return Stores(FileRunStore(data_dir, files), FileProjectStore(data_dir), FileMemoryStore(data_dir),
                          FileDesktopStore(data_dir, sealer))
        case "mongodb":
            database = connect(settings.database_url, RUN_INDEXES | MEMORY_INDEXES)
            return Stores(MongoRunStore(database, files), MongoProjectStore(database), MongoMemoryStore(database),
                          MongoDesktopStore(database, sealer))
        case other:
            raise ValueError(f"no store for {other}")
