"""A user's projects: listing, creating, renaming, and deleting one with its conversations."""

from dataclasses import asdict

from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from computer_use.api.shared import Api, busy, me
from computer_use.routes import body
from computer_use.runner import ConversationBusy
from computer_use.storage import MAX_PAGE


async def name_in(request: Request) -> str:
    name = (await body(request)).get("name")
    if not isinstance(name, str) or not name.strip():
        raise HTTPException(400, "name is required")
    return name


def project_routes(api: Api) -> list[Route]:
    projects = api.projects

    async def list_projects(request: Request) -> JSONResponse:
        return JSONResponse([asdict(each) for each in await projects.list(me(request))])

    async def new_project(request: Request) -> JSONResponse:
        return JSONResponse(asdict(await projects.create(me(request), await name_in(request))), 201)

    async def rename_project(request: Request) -> JSONResponse:
        name = await name_in(request)
        try:
            renamed = await projects.rename(me(request), request.path_params["project"], name)
        except ValueError as error:
            return JSONResponse({"error": str(error)}, 409)
        if renamed is None:
            raise HTTPException(404, "no such project")
        return JSONResponse(asdict(renamed))

    async def delete_project(request: Request) -> JSONResponse:
        """Deletes a project's conversations one by one, then the project. An active conversation returns 409; the
        earlier deletions stay, and the project and the rest are kept."""
        user = me(request)
        project = request.path_params["project"]
        runs = api.mine(request)
        if await projects.get(user, project) is None:
            raise HTTPException(404, "no such project")
        threads: list[str] = []
        before = None
        while True:
            page = await runs.conversations(project, before, MAX_PAGE)
            threads.extend(conversation.id for conversation in page.items)
            before = page.next
            if before is None:
                break
        for thread in threads:
            try:
                await api.erase(thread, user)
            except ConversationBusy as error:
                return busy(error.run)
        await projects.delete(user, project)
        return JSONResponse({"deleted": project, "conversations": threads})

    return [
        Route("/api/projects", list_projects),
        Route("/api/projects", new_project, methods=["POST"]),
        Route("/api/projects/{project}", rename_project, methods=["PATCH"]),
        Route("/api/projects/{project}", delete_project, methods=["DELETE"]),
    ]
