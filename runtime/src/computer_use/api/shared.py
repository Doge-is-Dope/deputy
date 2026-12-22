"""What the API's areas share: the stores, the runner, and finding a user's runs and conversations."""

import contextlib
import re
from dataclasses import dataclass, field

from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import JSONResponse

from computer_use.agent.main_agent import SUBAGENTS
from computer_use.agent.models import MAIN_AGENT
from computer_use.attachments import Uploads
from computer_use.config import Settings
from computer_use.desktops import Desktop, Desktops
from computer_use.runner import Runner
from computer_use.sandbox import CodeRunner, CodeRunnerError
from computer_use.storage import ProjectStore, Runs, RunStore, RunSummary

AGENTS = (MAIN_AGENT, *(each.agent for each in SUBAGENTS))
RUN_ID = re.compile(r"[\w-]+")
# Media files never change, so the browser may cache them. Shared caches may not: they show a desktop or attachments.
IMMUTABLE = {"Cache-Control": "private, max-age=31536000, immutable", "X-Content-Type-Options": "nosniff"}
DOWNLOAD = {"Content-Disposition": "attachment"}


def me(request: Request) -> str:
    return request.state.identity.id


def busy(run: str | None) -> JSONResponse:
    """409 for a conversation with a run in progress. `run` is None while that run is starting."""
    return JSONResponse({"error": "this conversation has a run in progress", "reason": "conversation", "run": run}, 409)


@dataclass(frozen=True)
class Api:
    settings: Settings
    max_steps: int
    store: RunStore
    projects: ProjectStore
    uploads: Uploads
    runner: Runner
    desktops: Desktops
    code_runner: CodeRunner | None
    # A run always belongs to the same conversation. Read its record once for all its media requests.
    run_threads: dict[tuple[str, str], str] = field(default_factory=dict)

    def mine(self, request: Request) -> Runs:
        return self.store.of(me(request))

    async def thread_of(self, runs: Runs, run: str) -> str | None:
        key = (runs.user, run)
        if key not in self.run_threads and RUN_ID.fullmatch(run):
            if thread := await runs.thread(run):
                self.run_threads[key] = thread
        return self.run_threads.get(key)

    async def run_of(self, request: Request) -> str:
        run = request.path_params["run"]
        if not await self.thread_of(self.mine(request), run):
            raise HTTPException(404, "no such run")
        return run

    async def runs_of(self, request: Request) -> list[RunSummary]:
        thread = request.path_params["thread"]
        listed = await self.mine(request).runs(thread) if RUN_ID.fullmatch(thread) else []
        if not listed:
            raise HTTPException(404, "no such conversation")
        return listed

    async def erase(self, thread: str, user: str) -> list[str]:
        """Deletes the conversation's records, then its files on the code runner."""
        deleted = await self.runner.delete(thread, user)
        for run in deleted:
            self.run_threads.pop((user, run), None)
        if self.code_runner is not None:
            # An unreachable runner drops the files itself after IDLE_DAYS unused.
            with contextlib.suppress(CodeRunnerError):
                await self.code_runner.delete(thread)
        return deleted

    async def project_of(self, request: Request, data: dict) -> str | None:
        """The project `data` names by "project" (an id) or "project_name" (created if missing). None if neither."""
        if (name := data.get("project_name")) is not None:
            if not isinstance(name, str) or not name.strip():
                raise HTTPException(400, "project_name is a name")
            return (await self.projects.create(me(request), name)).id
        id = data.get("project")
        if id is not None and not (isinstance(id, str) and await self.projects.get(me(request), id)):
            raise HTTPException(404, "no such project")
        return id

    def active(self, desktop: Desktop) -> str | None:
        """The run holding `desktop`, possibly another server's (such as the eval's)."""
        holder = self.desktops.lock(desktop.user, desktop.spec.id).holder()
        return holder.get("run") if holder else None

    async def awaiting(self, request: Request, desktop: Desktop):
        """The step awaiting the user's approval on `desktop`, if the run holding it is theirs."""
        pending = desktop.approvals.pending(run := self.active(desktop))
        return pending if pending is not None and await self.thread_of(self.mine(request), run) else None
