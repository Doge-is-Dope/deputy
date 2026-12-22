"""HTTP API for conversations and SSE events, plus the desktop, memory and sign-in routes. Only this server runs
agents; clients send their model and approval choices with each message. Each area's routes are in api/."""

import contextlib
from functools import partial

from starlette.applications import Starlette
from starlette.exceptions import HTTPException
from starlette.middleware import Middleware
from starlette.requests import Request
from starlette.responses import JSONResponse

from computer_use.adapters import build_code_runner, build_desktops, build_screen_judge, build_stores
from computer_use.agent.main_agent import run_turn
from computer_use.agent.title import Titles
from computer_use.api.conversations import conversation_routes
from computer_use.api.projects import project_routes
from computer_use.api.runs import run_routes
from computer_use.api.shared import Api, me
from computer_use.api.status import status_routes
from computer_use.api.uploads import upload_routes
from computer_use.attachments import Uploads
from computer_use.auth import Authenticate, build_authenticator
from computer_use.config import Settings
from computer_use.desktop.routes import desktop_routes
from computer_use.desktop.webrtc import ScreenShare
from computer_use.desktops import Desktops
from computer_use.memory.routes import memory_routes
from computer_use.runner import Runner


def create_app(settings: Settings, max_steps: int, desktops: Desktops | None = None) -> Starlette:
    """Builds the app. Tests pass `desktops` to replace the saved desktops."""
    store, projects, memory, saved = build_stores(settings)
    uploads = Uploads(store.files)
    authenticator = build_authenticator(settings)
    desktops = desktops if desktops is not None else build_desktops(settings, saved)
    code_runner = build_code_runner(settings)
    start_turn = partial(
        run_turn, settings, desktops=desktops, code_runner=code_runner, memory=memory,
        judge=build_screen_judge(settings),
    )
    runner = Runner(store, start_turn, Titles(settings))
    api = Api(settings, max_steps, store, projects, uploads, runner, desktops, code_runner)
    share = ScreenShare()
    ice_servers = []
    # A TURN server is useless without its password, and browsers reject one with an empty credential.
    if settings.turn_url and settings.turn_password:
        credential = settings.turn_password.get_secret_value()
        ice_servers.append({"urls": settings.turn_url, "username": "live", "credential": credential})

    @contextlib.asynccontextmanager
    async def lifespan(app: Starlette):
        async with contextlib.AsyncExitStack() as cleanup:
            # Callbacks run in reverse, so the store closes after the sessions and desktops.
            cleanup.push_async_callback(store.close)
            cleanup.push_async_callback(desktops.close)
            cleanup.push_async_callback(share.close)
            if code_runner is not None:
                cleanup.push_async_callback(code_runner.close)
            cleanup.push_async_callback(runner.close)
            yield

    async def http_error(request: Request, error: HTTPException) -> JSONResponse:
        return JSONResponse({"error": error.detail}, error.status_code)

    return Starlette(
        routes=[
            *authenticator.routes,
            *memory_routes(memory, me),
            *desktop_routes(desktops, share, me, api.awaiting),
            *status_routes(api, authenticator.login, ice_servers),
            *conversation_routes(api),
            *run_routes(api),
            *upload_routes(api),
            *project_routes(api),
        ],
        middleware=[Middleware(Authenticate, authenticator=authenticator)],
        exception_handlers={HTTPException: http_error},
        lifespan=lifespan,
    )
