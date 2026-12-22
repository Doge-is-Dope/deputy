"""The coding agent's tools, working in the conversation's folder on the code runner, and where it finds the attachments
there."""

import base64
import io
import logging
from typing import Annotated

from langchain_core.messages import ToolMessage
from langchain_core.tools import BaseTool, ToolException, tool
from PIL import Image
from pydantic import Field

from computer_use.files.media import IMAGE_MIME, MAX_IMAGE_SIDE, MAX_MEDIA_BYTES
from computer_use.dropoff import Load
from computer_use.sandbox import ATTACHMENTS_DIR, CodeRunner
from computer_use.tools.common import CallId

logger = logging.getLogger(__name__)

RUN_SECONDS = 120


class RunnerDropOff:
    """Where the coding agent finds the attachments: under ATTACHMENTS_DIR in its working folder. It only places:
    the coding agent links the files it makes itself."""

    def __init__(self, runner: CodeRunner):
        self.runner = runner

    async def place(self, thread: str, name: str, load: Load) -> str:
        path = f"{ATTACHMENTS_DIR}/{name}"
        if not await self.runner.has(thread, path):  # saves reading the file; the runner keeps one put meanwhile
            await self.runner.put(thread, path, await load())
        return path


def coding_tools(runner: CodeRunner, thread: str, task: str) -> list[BaseTool]:

    # A description, not a docstring, so the stated limit can't drift from RUN_SECONDS.
    @tool(description=(
        "Run commands with bash in your working folder; returns the exit code and what they printed, stdout and "
        f"stderr together, cut in the middle when long. A command still running after {RUN_SECONDS} seconds is stopped."
    ))
    async def bash(
        script: Annotated[str, Field(description="The commands, run with bash in your working folder.")],
    ) -> str:
        try:
            output = await runner.run(thread, task, script, RUN_SECONDS)
        except ValueError as refused:
            raise ToolException(f"Not executed: {refused}.")
        if output.code is None:
            raise ToolException(f"Stopped: it ran for more than {RUN_SECONDS} seconds. What it printed:\n{output.text}")
        return f"Exit code {output.code}.\n{output.text}"

    @tool
    async def write_file(
        path: Annotated[str, Field(description="A path in your working folder.")],
        content: Annotated[str, Field(description="The file's whole text.")],
    ) -> str:
        """Write a text file in your working folder, replacing any there."""
        try:
            return await runner.write(thread, path, content)
        except ValueError as refused:
            raise ToolException(f"Not executed: {refused}.")

    @tool
    async def view_image(
        path: Annotated[str, Field(description="An image's path in your working folder: PNG, JPEG or WebP.")],
        call_id: CallId,
    ) -> ToolMessage:
        """Look at an image in your working folder, at most 2048 pixels on its long side and 5 MB. Save any other
        picture as one first, such as with Pillow: another format, a frame, a page, a chart you drew."""
        try:
            data = await runner.read(thread, path)
        except FileNotFoundError:
            raise ToolException(f"Not executed: there is no {path} in your working folder.")
        except ValueError as refused:
            raise ToolException(f"Not executed: {refused}.")
        mime_type = viewable(path, data)
        image = {"type": "image", "base64": base64.b64encode(data).decode(), "mime_type": mime_type}
        return ToolMessage(content=[{"type": "text", "text": path}, image], tool_call_id=call_id, name="view_image")

    tools = [bash, write_file, view_image]
    for each in tools:  # the agent is told of a refused or failed command so it can work around it
        each.handle_tool_error = True
    return tools


def viewable(path: str, data: bytes) -> str:
    """The MIME type if a model accepts the image, else a ToolException saying how to fix it."""
    try:
        with Image.open(io.BytesIO(data), formats=tuple(IMAGE_MIME)) as image:
            kind, size = image.format, image.size
    except (OSError, Image.DecompressionBombError):
        raise ToolException(f"Not executed: {path} is not a PNG, JPEG or WebP image; save it as one first.") from None
    if max(size) > MAX_IMAGE_SIDE or len(data) > MAX_MEDIA_BYTES:
        raise ToolException(
            f"Not executed: {path} is {size[0]}x{size[1]}, {len(data) // 1024} KB; save a copy at most {MAX_IMAGE_SIDE} "
            f"pixels on its long side and {MAX_MEDIA_BYTES // 2**20} MB first."
        )
    return IMAGE_MIME[kind]
