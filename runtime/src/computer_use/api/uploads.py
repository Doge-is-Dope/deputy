"""Files the page uploads before a message attaches them."""

from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from computer_use.api.shared import DOWNLOAD, IMMUTABLE, Api, me
from computer_use.attachments import MAX_KEPT
from computer_use.files.media import BINARY, MEDIA_TYPES


def upload_routes(api: Api) -> list[Route]:
    uploads = api.uploads

    async def upload(request: Request) -> JSONResponse:
        """Stores a file to attach (bytes in the body, Content-Type, `?name=`) and returns its `attachments` id."""
        if int(request.headers.get("content-length") or 0) > MAX_KEPT:
            raise HTTPException(413, f"a file must be at most {MAX_KEPT // 2**20} MB")
        data = bytearray()
        async for chunk in request.stream():
            data += chunk
            if len(data) > MAX_KEPT:
                raise HTTPException(413, f"a file must be at most {MAX_KEPT // 2**20} MB")
        mime_type = request.headers.get("content-type", "").split(";", 1)[0].strip()
        try:
            upload_id = await uploads.put(me(request), request.query_params.get("name", ""), mime_type, bytes(data))
        except ValueError as error:
            raise HTTPException(400, str(error)) from None
        return JSONResponse({"id": upload_id}, 201)

    async def uploaded(request: Request) -> Response:
        """An upload as stored, so the page can show it full size before the message is sent."""
        try:
            mime_type, data = await uploads.get(me(request), request.path_params["upload"])
        except FileNotFoundError:
            raise HTTPException(404, "no such upload") from None
        mime_type = mime_type if mime_type in MEDIA_TYPES else BINARY
        return Response(data, media_type=mime_type, headers=IMMUTABLE | ({} if mime_type.startswith("image/") else DOWNLOAD))

    return [
        Route("/api/uploads", upload, methods=["POST"]),
        Route("/api/uploads/{upload}", uploaded),
    ]
