"""Who is signed in, and the status the page polls: models, sessions in progress, connected desktops."""

import asyncio
from dataclasses import asdict

from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from computer_use.agent.catalog import model_name
from computer_use.agent.models import efforts, offered, starting, unavailable
from computer_use.agent.title import title_model
from computer_use.api.shared import AGENTS, Api, me
from computer_use.computers import Status
from computer_use.desktops import Desktop


def status_routes(api: Api, login: str, ice_servers: list[dict]) -> list[Route]:
    settings, runner = api.settings, api.runner

    def running(user: str) -> list[dict]:
        """The user's sessions in progress, by first turn and conversation. A session stays listed until it is quiet,
        including between a task's end and the turn it wakes."""
        return [
            {
                "run": run,
                "thread": thread,
                "goal": session.goal,
                "turn": session.turn,
                "tasks": list(session.tasks),
                "pending": [{"id": m.id, "text": m.text} for m in session.inbox.pending()],
                "queued": [{"id": m.id, "text": m.text} for m in session.inbox.queued()],
                "read": [m.id for m in session.inbox.delivered()],
            }
            for thread, run, session in runner.active_sessions(user)
        ]

    async def desktop_status(request: Request, desktop: Desktop) -> dict:
        """How a connected desktop is reached, who has it, and any approval waiting."""
        try:
            status = await desktop.computer.status()
        except Exception as error:  # e.g. no display: the desktop shows as unreachable
            status = Status(False, f"{type(error).__name__}: {error}")
        return {
            "id": desktop.spec.id,
            "name": desktop.spec.name,
            "os": desktop.os,
            # final: waiting won't fix it soon (sign-in refused, or no answer); reason: a code for why (computers)
            "computer": asdict(status),
            "control": asdict(desktop.control.read()),
            "active": api.active(desktop),
            "approval": asdict(pending) if (pending := await api.awaiting(request, desktop)) else None,
            "windows_tools": asdict(await desktop.tools.status()) if desktop.tools else None,
        }

    async def status(request: Request) -> JSONResponse:
        user = me(request)
        return JSONResponse({
            # The runtime stores no user choices: the page works out each agent's from these and sends them.
            "defaults": starting(settings, AGENTS),
            "title_model": asdict(title_model(settings)),  # shown read-only in settings
            "models": [
                {"id": spec, "name": model_name(spec), "efforts": list(efforts(spec)), "unavailable": unavailable(settings, spec)}
                for spec in offered(settings)
            ],
            "max_steps": api.max_steps,
            "running": running(user),
            # Changes when a conversation gets a title, so the page reloads the list.
            "titles_revision": await api.mine(request).revision(),
            "error": (
                {"run": runner.error["run"], "message": runner.error["message"]}
                if runner.error and runner.error["user"] == user else None
            ),
            # In parallel, so one silent Windows Tools host holds up no other desktop.
            "desktops": list(await asyncio.gather(
                *(desktop_status(request, each) for each in await api.desktops.connected_of(user))
            )),
            "code_runner": asdict(await api.code_runner.status()) if api.code_runner else None,
            # Whether the user may create a Linux computer here: the desktop launcher is up.
            "local_computers": api.desktops.local_on(),
            "ice_servers": ice_servers,
        })

    async def session(request: Request) -> JSONResponse:
        """Who the page is signed in as, and how. Requests without a valid sign-in get 401 before this."""
        return JSONResponse({**asdict(request.state.identity), "login": login})

    return [
        Route("/api/session", session),
        Route("/api/status", status),
    ]
