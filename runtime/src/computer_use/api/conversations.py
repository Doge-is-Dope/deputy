"""A user's conversations: listing, search, their runs and code-runner files, renaming, moving, starring, stopping
and deleting."""

from dataclasses import asdict
from urllib.parse import quote

from starlette.datastructures import QueryParams
from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from computer_use.agent.title import MAX_CHARS
from computer_use.api.shared import RUN_ID, Api, busy, me
from computer_use.files.media import BINARY
from computer_use.routes import body
from computer_use.runner import ConversationBusy
from computer_use.sandbox import CodeRunnerError
from computer_use.storage import ALL, HITS, PAGE, TURN, cursor_of, page_limit

PICTURES = {"png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg", "webp": "image/webp"}


def limit_of(params: QueryParams, default: int) -> int:
    limit = params.get("limit", str(default))
    if not limit.isdigit() or int(limit) < 1:
        raise HTTPException(400, "limit must be a whole number from 1")
    return int(limit)


def conversation_routes(api: Api) -> list[Route]:

    async def list_conversations(request: Request) -> JSONResponse:
        """The user's conversations, most recent first. `?project=` is an id, empty for none, or absent for all;
        `?starred=` is 1, 0, or absent for both; `?before=` takes a page's `next`; `?limit=` goes up to 100."""
        params = request.query_params
        project = params.get("project", ALL) or None
        if params.get("starred", "1") not in ("0", "1"):
            raise HTTPException(400, "starred must be 0 or 1")
        starred = None if "starred" not in params else params["starred"] == "1"
        try:
            page = await api.mine(request).conversations(project, params.get("before"), limit_of(params, PAGE), starred)
        except ValueError:
            raise HTTPException(400, "before must be a page's next") from None
        return JSONResponse({"items": [asdict(each) for each in page.items], "next": page.next})

    async def conversation_runs(request: Request) -> JSONResponse:
        """A conversation's runs, oldest first, by its id or any run's id. 404 if it isn't the user's."""
        mine, id = api.mine(request), request.path_params["thread"]
        thread = await mine.thread(id) if RUN_ID.fullmatch(id) else None
        found = await mine.runs(thread) if thread else []
        if not found:
            raise HTTPException(404, "no such conversation")
        return JSONResponse([asdict(each) for each in found])

    async def search(request: Request) -> JSONResponse:
        """Conversations whose title or text contains `?q=`, most recent first. `?before=` and `?limit=` as above."""
        params = request.query_params
        query, limit = params.get("q", "").strip(), page_limit(limit_of(params, HITS))
        try:
            # One extra hit tells whether another page follows.
            hits = await api.mine(request).search(query, limit + 1, params.get("before")) if query else []
        except ValueError:
            raise HTTPException(400, "before must be a page's next") from None
        after = cursor_of(hits[limit - 1].conversation) if len(hits) > limit else None
        return JSONResponse({"items": [asdict(hit) for hit in hits[:limit]], "next": after})

    async def download(request: Request) -> Response:
        """A file the coding agent left in the conversation's folder on the code runner."""
        thread, path = request.path_params["thread"], request.path_params["path"]
        await api.runs_of(request)
        if api.code_runner is None:
            raise HTTPException(503, "code runner is unavailable")
        try:
            data = await api.code_runner.read(thread, path)
        except FileNotFoundError:
            raise HTTPException(404, "no such file") from None
        except ValueError as error:
            raise HTTPException(400, str(error)) from None
        except CodeRunnerError:
            raise HTTPException(503, "code runner is unavailable") from None
        # Pictures get their image type so the reply can show them. SVG never does: it can run scripts.
        extension = path.rsplit(".", 1)[-1].lower()
        media_type = PICTURES.get(extension, BINARY)
        return Response(data, media_type=media_type, headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(path.rsplit('/', 1)[-1], safe='')}",
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        })

    async def delete_conversation(request: Request) -> JSONResponse:
        """Erases a conversation's runs, records and screenshots for good."""
        thread = request.path_params["thread"]
        await api.runs_of(request)
        try:
            deleted = await api.erase(thread, me(request))
        except ConversationBusy as error:
            return busy(error.run)
        return JSONResponse({"deleted": deleted})

    async def write(request: Request, run: str, event: dict) -> None:
        mine = api.mine(request)
        api.runner.live.publish(run, mine.append(run, event))
        await mine.flush(run)

    async def update_conversation(request: Request) -> JSONResponse:
        """Renames, moves or stars a conversation; `"project": null` moves it to recents. Titles go in the latest
        turn, project and star in the first; all append events without interrupting a run."""
        thread = request.path_params["thread"]
        turns = [each.id for each in await api.runs_of(request) if each.kind == TURN]
        data = await body(request)
        if "starred" in data and not isinstance(data["starred"], bool):
            raise HTTPException(400, "starred is true or false")
        changes = {}
        if "title" in data:
            title = data["title"]
            if not isinstance(title, str) or not title.strip():
                raise HTTPException(400, "title is required")
            changes["title"] = " ".join(title.split())[:MAX_CHARS].rstrip()
            await write(request, turns[-1], {"type": "title", "text": changes["title"], "by": "user"})
        if "project" in data or "project_name" in data:
            changes["project"] = await api.project_of(request, data)
            await write(request, turns[0], {"type": "project", "project": changes["project"], "by": "user"})
        if "starred" in data:
            changes["starred"] = data["starred"]
            await write(request, turns[0], {"type": "star", "starred": changes["starred"], "by": "user"})
        if not changes:
            raise HTTPException(400, "title, project or starred is required")
        return JSONResponse({"thread": thread, **changes})

    async def stop_conversation(request: Request) -> JSONResponse:
        run = api.runner.running(me(request)).get(request.path_params["thread"])
        if run is None:
            return JSONResponse({"error": "this conversation is not in progress"}, 409)
        await api.runner.stop(run)
        return JSONResponse({"stopped": True})

    return [
        Route("/api/conversations", list_conversations),
        Route("/api/conversations/{thread}/runs", conversation_runs),
        Route("/api/conversations/{thread}/files/{path:path}", download),
        Route("/api/search", search),
        Route("/api/conversations/{thread}/stop", stop_conversation, methods=["POST"]),
        Route("/api/conversations/{thread}", delete_conversation, methods=["DELETE"]),
        Route("/api/conversations/{thread}", update_conversation, methods=["PATCH"]),
    ]
