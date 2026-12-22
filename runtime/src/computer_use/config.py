"""Runtime settings, read from environment variables or `.env`; and the choices a user sends with each run."""

from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="CU_", env_file=".env", extra="ignore", validate_by_name=True)

    # Also used for step review. Per-run choices override these.
    main_model: str = "openai:gpt-6.1-terra"
    main_effort: str = "medium"
    # Empty values inherit the main agent.
    computer_model: str = "openai:gpt-6.1-terra"
    computer_effort: str = "medium"
    # The model that names conversations. Empty uses agent.title.MODEL.
    title_model: str = ""

    # Provider keys keep their usual names; `.env` is not exported to os.environ.
    anthropic_api_key: SecretStr | None = Field(default=None, validation_alias="ANTHROPIC_API_KEY")
    openai_api_key: SecretStr | None = Field(default=None, validation_alias="OPENAI_API_KEY")

    # "none" (allowed only on the loopback address unless set explicitly), "token" (CU_AUTH_TOKEN), or "proxy". With
    # "proxy", a sign-in proxy names the user in auth_header, trusted only from the auth_proxies addresses.
    auth: Literal["none", "token", "proxy"] = "none"
    auth_token: SecretStr | None = None
    auth_header: str = "X-Forwarded-User"
    auth_proxies: str = "127.0.0.1/32,::1/128"
    # Where the deployment publishes the page and live view (compose.yaml's ports).
    bind: str = "127.0.0.1"

    data_dir: Path = Path("data")
    # Stores runs, projects, memories and saved computers: empty for files under data_dir, else a database URL.
    database_url: str = ""
    # Shared-volume Unix socket; unset means no coding agent, and while unreachable coding tasks fail at once.
    code_runner_url: str | None = "unix:///run/code-runner/runner.sock"
    # The desktop launcher's Unix socket, for the Linux desktops users create; unset, they can't. While it does not
    # answer, none is created or started.
    desktop_launcher: str | None = None

    # Seals saved desktops' passwords and Windows Tools URLs (32 bytes, URL-safe base64); without it, no secrets.
    secret_key: SecretStr | None = None
    # One folder per connected desktop, <user>/<id>/ (desktops.py). Local to the container: an RDP keyboard pipe lives there.
    sessions_dir: Path = Path("/tmp/desktops")

    web_url: str = "http://localhost:5173"
    # A TURN server relaying the live view when the browser can't reach the runtime, as from the Mac into a Docker
    # container. Example: "turn:localhost:3478?transport=tcp".
    turn_url: str | None = None
    turn_password: SecretStr | None = None  # for the user "live"; entrypoint.sh makes a new one each start

    @field_validator("database_url")
    @classmethod
    def _known_database(cls, url: str) -> str:
        database_of(url)
        return url

    @property
    def database(self) -> "Database | None":
        return database_of(self.database_url)


Database = Literal["mongodb"]
DATABASES: dict[str, Database] = {"mongodb": "mongodb", "mongodb+srv": "mongodb"}


def database_of(url: str) -> Database | None:
    """The URL's database kind, or None for files; ValueError for an unsupported scheme."""
    if not url:
        return None
    scheme = url.partition("://")[0]
    if scheme not in DATABASES:
        raise ValueError(f"no store for {scheme}:// (supported: {', '.join(DATABASES)})")
    return DATABASES[scheme]


Approvals = Literal["ask", "auto"]
APPROVALS: tuple[Approvals, ...] = ("ask", "auto")


# Makes a subagent's model or effort follow the main agent's, as it is when the task starts.
FOLLOW = "follow"


@dataclass(frozen=True)
class Choice:
    """An agent's model, as "provider:model", and reasoning effort."""

    model: str
    effort: str


@dataclass(frozen=True)
class RunChoices:
    """Per-message choices held by the browser. Missing ones use Settings; FOLLOW inherits the main agent. Memory is
    off unless sent, so CLI and eval runs neither learn nor use what the user taught on the page."""

    agents: dict[str, dict[str, str]] = field(default_factory=dict)
    approvals: Approvals = "ask"
    timezone: str | None = None  # IANA, e.g. "Asia/Taipei"
    learn: bool = False  # the main agent may remember rules from the user's corrections
    recall: bool = False  # the run is told the rules it remembers and passes them to its tasks
    commands: bool = True  # the desktop agent may run commands on Windows, where a Windows Tools host is set


@lru_cache
def get_settings() -> Settings:
    return Settings()
