"""Runs: a message that starts one or steers the one in progress, its live events, its media, stopping it, and its
approval choice."""

import asyncio
import io
import json
import re
import traceback
from functools import partial
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from PIL import Image
from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import JSONResponse, Response, StreamingResponse
from starlette.routing import Route

from computer_use.agent.history import can_continue
from computer_use.agent.models import MAIN_AGENT
from computer_use.api.shared import AGENTS, DOWNLOAD, IMMUTABLE, RUN_ID, Api, busy, me
from computer_use.config import APPROVALS, FOLLOW, RunChoices
from computer_use.files.media import BINARY, MEDIA_TYPES
from computer_use.routes import body
from computer_use.runner import ConversationBusy
from computer_use.storage import Runs

FILE_TYPES = {extension: media_type for media_type, extension in MEDIA_TYPES.items()}
# A conversation's media file name. Non-image ones are sent as downloads, never shown in place.
MEDIA_FILE = re.compile(r"[\w-]+\.([a-z0-9]{1,10})")
# Fixed so each thumbnail is made once and cached.
THUMBNAIL_WIDTHS = (160, 192, 400)
KEEPALIVE_SECONDS = 15
NOT_CONTINUABLE = "this conversation cannot be continued: no supported record"


def thumbnail(data: bytes, width: int) -> bytes:
    with Image.open(io.BytesIO(data)) as image:
        height = max(1, round(image.height * width / image.width))
        small = image.convert("RGB").resize((width, height), Image.LANCZOS)
    out = io.BytesIO()
    small.save(out, "WEBP", quality=80)
    return out.getvalue()


def known_zone(name: str) -> bool:
    try:
        ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        return False
    return True


async def file_of(runs: Runs, thread: str, name: str) -> bytes:
    try:
        return await runs.get_media(thread, name)
    except FileNotFoundError:
        raise HTTPException(404, "no such file") from None


def choices_of(data: dict) -> RunChoices:
    """The choices sent with a message. Stale models, efforts or agents are not refused (unknown agents are dropped,
    `models.chosen` falls back), so a page with old saved choices can still send."""
    approvals = data.get("approvals", "ask")
    if approvals not in APPROVALS:
        raise HTTPException(400, 'approvals must be "ask" or "auto"')
    agents = data.get("agents", {})
    if not isinstance(agents, dict) or not all(
        isinstance(chosen, dict) and set(chosen) <= {"model", "effort"}
        and all(isinstance(value, str) and value for value in chosen.values())
        for chosen in agents.values()
    ):
        raise HTTPException(400, "agents must map an agent to its model and effort")
    timezone = data.get("timezone")
    if timezone is not None and not (isinstance(timezone, str) and known_zone(timezone)):
        raise HTTPException(400, 'timezone must be an IANA time zone, such as "Asia/Taipei"')
    memory = data.get("memory", {})
    if not (isinstance(memory, dict) and set(memory) <= {"learn", "use"}
            and all(isinstance(value, bool) for value in memory.values())):
        raise HTTPException(400, "memory must say learn and use, each true or false")
    commands = data.get("commands", True)
    if not isinstance(commands, bool):
        raise HTTPException(400, "commands must be true or false")
    return RunChoices(
        {
            agent: {key: value for key, value in chosen.items() if agent != MAIN_AGENT or value != FOLLOW}
            for agent, chosen in agents.items()
            if agent in AGENTS
        },
        approvals,
        timezone,
        memory.get("learn", False),
        memory.get("use", False),
        commands,
    )


def run_routes(api: Api) -> list[Route]:
    runner, uploads, desktops = api.runner, api.uploads, api.desktops

    def steps_of(data: dict) -> int:
        steps = data.get("max_steps", api.max_steps)
        if not isinstance(steps, int) or not 1 <= steps <= 200:
            raise HTTPException(400, "max_steps must be a whole number from 1 to 200")
        return steps

    async def new_run(request: Request) -> JSONResponse:
        data = await body(request)
        goal = data.get("goal")
        if not isinstance(goal, str) or not goal.strip():
            raise HTTPException(400, "goal is required")
        thread = data.get("thread")
        if thread is not None and not (
            isinstance(thread, str) and RUN_ID.fullmatch(thread) and await can_continue(api.mine(request), thread)
        ):
            raise HTTPException(404, NOT_CONTINUABLE)
        goal = goal.strip()
        choices = choices_of(data)
        # Saved computers the message names (an @ mention, or the CLI's --desktop), told to the main agent. An unknown
        # id is refused so a typo doesn't go unnoticed.
        computers = data.get("computers", [])
        if not (isinstance(computers, list) and all(isinstance(each, str) for each in computers)):
            raise HTTPException(400, "computers must be saved computers' ids")
        saved = {each.id for each in await desktops.store.list(me(request))} if computers else set()
        if unknown := [each for each in computers if each not in saved]:
            raise HTTPException(400, f"no saved computer {', '.join(unknown)}")
        queued = data.get("queue", False)  # wait for the run in progress to end instead of steering it
        if not isinstance(queued, bool):
            raise HTTPException(400, "queue must be true or false")
        try:
            attached = data.get("attachments", [])
            # A file the model can't read needs a task that opens it: a coding task, or one on a saved computer that
            # Windows Tools can put files on.
            opener = bool(attached) and (api.code_runner is not None or any(
                each.has_tools for each in await desktops.store.list(me(request))))
            media = await uploads.blocks(me(request), attached, opener=opener)
        except ValueError as error:
            raise HTTPException(400, str(error)) from None
        # A message during a run steers that run. One with attachments always starts a new run, so it finds it busy.
        if thread is not None and not media:
            try:
                sent = runner.send(thread, goal, choices, queued, computers)
            except ConversationBusy as error:
                return busy(error.run)
            if sent is not None:
                run, message = sent
                return JSONResponse({"id": run, "thread": thread, "message": message.id}, 202)
        project = None if thread is not None else await api.project_of(request, data)
        steps = steps_of(data)
        try:
            run = await runner.start(
                goal, steps, thread=thread, computers=computers,
                choices=choices, project=project, user=me(request), media=media,
                # Uploads are deleted once the run has its own copies, and kept if the message is refused.
                kept=partial(uploads.delete, me(request), attached),
            )
        except ConversationBusy as error:
            return busy(error.run)
        except Exception as error:
            if thread is not None and not await can_continue(api.mine(request), thread):  # deleted since it was checked
                raise HTTPException(404, NOT_CONTINUABLE) from error
            traceback.print_exception(error)
            return JSONResponse({"error": f"{type(error).__name__}: {error}"}, 500)
        return JSONResponse({"id": run, "thread": thread or run}, 201)

    async def events(request: Request) -> StreamingResponse:
        """Server-sent events for a run. Lines are numbered, so a reconnecting page gets only what it missed; "done"
        follows once the run ends (at once for another server's). While the main agent writes, unnumbered "draft" (the
        reply so far, final or not) then "delta" events follow. Model messages, most of a log, need `?full=1`."""
        run, runs = await api.run_of(request), api.mine(request)
        seen = request.headers.get("last-event-id", "")
        after = int(seen) if seen.isdigit() else -1
        full = request.query_params.get("full") == "1"

        def said(kind: str, data: dict) -> str:
            return f"event: {kind}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"

        def line(index: int, event: dict) -> str:
            shown = event if full else {key: value for key, value in event.items() if key != "message"}
            return f"id: {index}\ndata: {json.dumps(shown, ensure_ascii=False)}\n\n"

        async def stream():
            # Watch before any await so no event slips in between; what the view already saw is read from the store.
            with runner.live.watch(run) as view:
                if view is None:  # an ended run, or another server's
                    for index, event in enumerate(await runs.events(run, after, messages=full), after + 1):
                        yield line(index, event)
                    yield said("done", {})
                    return
                boundary = view.seen
                ended = False
                sent = after
                # Only what a reconnecting page is missing, often a small part of a long log.
                missed = (await runs.events(run, after, messages=full))[:max(0, boundary - after - 1)]
                for sent, event in enumerate(missed, after + 1):
                    yield line(sent, event)
                    ended = ended or event["type"] == "end"
                if ended:
                    yield said("done", {})
                    return
                if view.draft is not None:
                    yield said("draft", view.draft)
                while True:
                    try:
                        item = await asyncio.wait_for(view.updates.get(), KEEPALIVE_SECONDS)
                    except TimeoutError:
                        yield ": keepalive\n\n"
                        continue
                    if item.kind == "resync":
                        return
                    if item.kind == "line":
                        if item.index > sent:
                            yield line(item.index, item.data)
                            sent = item.index
                        if item.data["type"] == "end":
                            yield said("done", {})
                            return
                    else:
                        yield said(item.kind, item.data)
                        if item.kind == "done":
                            return

        return StreamingResponse(stream(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})

    async def media_file(request: Request) -> Response:
        """A screenshot or attachment of the run's conversation; with `?w=`, a thumbnail at that width."""
        run, name, runs = request.path_params["run"], request.path_params["name"], api.mine(request)
        if not (named := MEDIA_FILE.fullmatch(name)) or (thread := await api.thread_of(runs, run)) is None:
            raise HTTPException(404, "no such file")
        media_type = FILE_TYPES.get(named[1], BINARY)
        width = request.query_params.get("w")
        if width is not None and (
            not media_type.startswith("image/") or not width.isdigit() or int(width) not in THUMBNAIL_WIDTHS
        ):
            raise HTTPException(400, f"w must be one of {', '.join(map(str, THUMBNAIL_WIDTHS))}, for an image")
        if width is None:
            data = await file_of(runs, thread, name)
            return Response(data, media_type=media_type, headers=IMMUTABLE | ({} if media_type.startswith("image/") else DOWNLOAD))
        # Made on first request and stored, since many are never requested.
        wanted = f"thumbs/{width}/{name}.webp"
        try:
            data = await runs.get_media(thread, wanted)
        except FileNotFoundError:
            data = await asyncio.to_thread(thumbnail, await file_of(runs, thread, name), int(width))
            await runs.put_media(thread, wanted, data)
        return Response(data, media_type="image/webp", headers=IMMUTABLE)

    async def stop_run(request: Request) -> JSONResponse:
        """Stops one run: a turn (its tasks keep going) or a task (the other tasks keep going)."""
        run = await api.run_of(request)
        if not await runner.stop_one(run):
            return JSONResponse({"error": "this run is not in progress"}, 409)
        return JSONResponse({"stopped": True})

    async def withdraw_message(request: Request) -> JSONResponse:
        """Withdraws a message no agent has read yet, or one queued for the next run. 409 once it was read."""
        run = await api.run_of(request)
        inbox = runner.inbox(run)
        if inbox is None or not inbox.withdraw(request.path_params["message"]):
            return JSONResponse({"error": "this message has been read"}, 409)
        return JSONResponse({"withdrawn": True})

    async def choose_approvals(request: Request) -> JSONResponse:
        """Changes at once how the run in progress handles approvals. Model changes apply from the next run."""
        run = await api.run_of(request)
        approvals = (await body(request)).get("approvals")
        if approvals not in APPROVALS:
            raise HTTPException(400, 'approvals must be "ask" or "auto"')
        if not runner.choose(run, approvals):
            return JSONResponse({"error": "this run is not in progress here"}, 409)
        return JSONResponse({"run": run, "approvals": approvals})

    return [
        Route("/api/runs", new_run, methods=["POST"]),
        Route("/api/runs/{run}/events", events),
        Route("/api/runs/{run}/files/{name}", media_file),
        Route("/api/runs/{run}/stop", stop_run, methods=["POST"]),
        Route("/api/runs/{run}/messages/{message}", withdraw_message, methods=["DELETE"]),
        Route("/api/runs/{run}/approvals", choose_approvals, methods=["POST"]),
    ]
