"""Routes for saved desktops (secrets go in, never out) and a connected one's screen, live view, control, approval.
A refusal is {"error": English text, "reason": a code from computers, or "desktop" when a run holds the desktop}.
`reason` is always there in refusals and list items, "" when there is none; a missing computer (404) or a
body of the wrong shape gets {"error"} alone."""

from collections.abc import Awaitable, Callable
from dataclasses import asdict, replace
from secrets import token_hex

from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from computer_use.computers import USER_LIMIT, ComputerError, Refused
from computer_use.local_desktops import LauncherError
from computer_use.desktop.control import Approval, ControlSyncError, DesktopBusy, hand_over
from computer_use.desktop.webrtc import ScreenShare
from computer_use.desktops import Desktop, Desktops, wait_connected
from computer_use.routes import body
from computer_use.storage.desktops import DESKTOP_ID, DesktopSpec, SealError, Secrets, save_numbered

TEXTS = ("name", "kind", "address", "username", "domain")

MAX_NOTE = 1000
ANSWERED_FROM = ("web", "cli")


def desktop_routes(
    desktops: Desktops, share: ScreenShare, me: Callable[[Request], str],
    awaiting: Callable[[Request, Desktop], Awaitable[Approval | None]],
) -> list[Route]:
    """`awaiting` gives the step the user may answer, if the desktop's run is theirs. Connecting, disconnecting and
    deleting a desktop take its run lock."""

    def id_of(request: Request) -> str:
        """The path's desktop id, checked because it names folders."""
        id = request.path_params["desktop"]
        if not DESKTOP_ID.fullmatch(id):
            raise HTTPException(404, "no such computer")
        return id

    async def connected(request: Request) -> Desktop:
        """The user's own connected desktop."""
        if (desktop := await desktops.get(me(request), id_of(request))) is None:
            raise HTTPException(404, "this computer is not connected")
        return desktop

    def refused(error: Exception, status: int) -> JSONResponse:
        reason = error.reason if isinstance(error, (Refused, ComputerError)) else ""
        return JSONResponse({"error": str(error), "reason": reason}, status)

    # --- saved desktops ---

    def shown(spec: DesktopSpec) -> dict:
        """A saved desktop (DesktopSpec) with why it can't connect here now (`reason`, "" if it can)."""
        return {**asdict(spec), "reason": desktops.refusal(spec)}

    async def listed(request: Request) -> JSONResponse:
        """The user's saved desktops and the connected ones' ids."""
        return JSONResponse({
            "items": [shown(each) for each in await desktops.store.list(me(request))],
            "connected": [each.spec.id for each in await desktops.connected_of(me(request))],
        })

    async def save(request: Request, id: str, created: bool) -> JSONResponse:
        """DesktopSpec's fields but its OS, which follows the kind (a local computer runs Linux, a remote one Windows),
        and its secrets, password and tools_url (missing keeps the saved one, "" removes it). A missing kind keeps the
        saved one (rdp for a new computer). Unnamed, a remote computer takes its address and a new local one a name
        the server picks (Desktops.create_local); those, and any new local computer's name, get " 2", " 3"… if
        taken; a name the user typed is refused. A new local computer is refused while the launcher is off or the user
        has as many as they may."""
        data = await body(request)
        texts = {key: data.get(key, "") for key in TEXTS}
        secrets = {key: data.get(key) for key in ("password", "tools_url")}
        if not all(isinstance(value, str) for value in texts.values()) \
                or not all(value is None or isinstance(value, str) for value in secrets.values()):
            raise HTTPException(400, f"{', '.join(TEXTS)}, password and tools_url are text")
        before = None if created else await desktops.store.get(me(request), id)
        if "kind" not in data:
            texts["kind"] = before.kind if before else "rdp"
        spec = DesktopSpec(id, **texts, os="linux" if texts["kind"] == "local" else "windows")
        defaulted = not spec.name.strip()
        if defaulted and spec.kind != "local":
            spec = replace(spec, name=spec.address)
        try:
            if spec.kind == "local" and before is None:
                saved = await desktops.create_local(me(request), spec, Secrets(**secrets))
            elif defaulted:
                saved = await save_numbered(desktops.store, me(request), spec, Secrets(**secrets))
            else:
                saved = await desktops.store.save(me(request), spec, Secrets(**secrets))
        except ComputerError as error:  # no new local computer
            return refused(error, 409 if error.reason == USER_LIMIT else 503)
        except ValueError as error:  # its text names a Windows Tools URL's shape, never the URL and token
            return refused(error, 400)
        return JSONResponse(shown(saved))

    async def create(request: Request) -> JSONResponse:
        """A new computer, under an id the server makes."""
        return await save(request, token_hex(6), created=True)

    async def edit(request: Request) -> JSONResponse:
        """Saves the computer of the path's id, adding it if there is none."""
        return await save(request, request.path_params["desktop"], created=False)

    async def delete(request: Request) -> JSONResponse:
        id = id_of(request)
        try:
            deleted = await desktops.delete(me(request), id)
        except DesktopBusy as error:
            return busy(error)
        except LauncherError as error:
            return refused(error, 503)
        except ComputerError as error:  # connected
            return refused(error, 409)
        if not deleted:
            raise HTTPException(404, "no such computer")
        return JSONResponse({"deleted": id})

    def busy(error: DesktopBusy) -> JSONResponse:
        return JSONResponse({"error": "a run is using the computer", "reason": "desktop", "run": error.run}, 409)

    async def connect(request: Request) -> JSONResponse:
        """Connected, with the status it reached (`reason` says why it is not signed in); or refused, 503, e.g. a local
        desktop with no room on the host (host_full)."""
        id = id_of(request)
        try:
            with desktops.lock(me(request), id):
                desktop = await desktops.connect(me(request), id)
                status = await wait_connected(desktop)  # signed in, or why not
        except DesktopBusy as error:
            return busy(error)
        except LookupError:
            raise HTTPException(404, "no such computer") from None
        except (ComputerError, SealError) as error:
            return refused(error, 503)
        return JSONResponse({"connected": id, "status": {
            "connected": status.connected, "detail": status.detail, "reason": status.reason,
        }})

    async def disconnect(request: Request) -> JSONResponse:
        id = id_of(request)
        # Still connected though no longer saved (as after a restore) is the user's to end.
        if await desktops.get(me(request), id) is None and await desktops.store.get(me(request), id) is None:
            raise HTTPException(404, "no such computer")
        try:
            with desktops.lock(me(request), id):
                await desktops.disconnect(me(request), id)
        except DesktopBusy as error:
            return busy(error)
        except ComputerError as error:  # the launcher did not stop a local desktop
            return refused(error, 503)
        return JSONResponse({"disconnected": id})

    # --- a connected desktop ---

    async def screen(request: Request) -> Response:
        desktop = await connected(request)
        try:
            frame = await desktop.computer.screenshot()
        except Exception as error:  # e.g. no display: the desktop is unreachable
            return JSONResponse({"error": f"{type(error).__name__}: {error}"}, 503)
        return Response(frame.png, media_type="image/png", headers={"Cache-Control": "no-store"})

    async def live(request: Request) -> JSONResponse:
        """WebRTC signalling: the page's offer in, the answer out, each with all its candidates."""
        desktop = await connected(request)
        offer = (await body(request)).get("sdp")
        if not isinstance(offer, str):
            raise HTTPException(400, "expected an SDP offer")
        return JSONResponse({"type": "answer", "sdp": await share.answer(offer, desktop.computer, desktop.control)})

    async def approve(request: Request) -> JSONResponse:
        """Approves or rejects the pending step, with an optional note. A takeover (…/control) answers it too."""
        desktop = await connected(request)
        data = await body(request)
        id, decision, note = data.get("id"), data.get("decision"), data.get("message", "")
        by = data.get("by", "web")
        if not isinstance(id, str) or decision not in ("approve", "reject"):
            raise HTTPException(400, 'expected {"id": …, "decision": "approve" or "reject"}')
        if not isinstance(note, str) or len(note) > MAX_NOTE:
            raise HTTPException(400, f"message must be text of at most {MAX_NOTE} characters")
        if by not in ANSWERED_FROM:
            raise HTTPException(400, f"by must be one of {', '.join(ANSWERED_FROM)}")
        pending = await awaiting(request, desktop)
        if pending is None or pending.id != id or not desktop.approvals.decide(id, decision, note.strip(), by):
            return JSONResponse({"error": "this step is not awaiting approval"}, 409)
        return JSONResponse({"id": id, "decision": decision})

    async def set_control(request: Request) -> JSONResponse:
        desktop = await connected(request)
        data = await body(request)
        owner, by = data.get("owner"), data.get("by", "web")
        if owner not in ("agent", "user"):
            raise HTTPException(400, 'owner must be "agent" or "user"')
        reason = f"taken over from {by}" if owner == "user" else f"returned from {by}"
        # Responds once the action in flight is sent, so it can't race a page that took over.
        try:
            return JSONResponse(asdict(await hand_over(desktop.control, desktop.computer, owner, reason)))
        except ControlSyncError as error:
            return JSONResponse({"error": str(error)}, 503)

    return [
        Route("/api/desktops", listed),
        Route("/api/desktops", create, methods=["POST"]),
        Route("/api/desktops/{desktop}", edit, methods=["PUT"]),
        Route("/api/desktops/{desktop}", delete, methods=["DELETE"]),
        Route("/api/desktops/{desktop}/connect", connect, methods=["POST"]),
        Route("/api/desktops/{desktop}/disconnect", disconnect, methods=["POST"]),
        Route("/api/desktops/{desktop}/screen", screen),
        Route("/api/desktops/{desktop}/live", live, methods=["POST"]),
        Route("/api/desktops/{desktop}/control", set_control, methods=["POST"]),
        Route("/api/desktops/{desktop}/approval", approve, methods=["POST"]),
    ]
