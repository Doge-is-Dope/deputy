"""The main agent's tool to look at a file the user attached, and how much of the model's input attachments take."""

import asyncio
from typing import Annotated

from langchain.tools import InjectedState
from langchain_core.messages import ToolMessage
from langchain_core.tools import BaseTool, ToolException, tool
from pydantic import Field

from computer_use.agent.background import from_user
from computer_use.budget import READ_PAGES
from computer_use.files.media import MEDIA_TYPES, PDF
from computer_use.files.pdf import pages_of
from computer_use.prompts import notes
from computer_use.prompts.main import ATTACHMENT_FIRST_PAGE, ATTACHMENT_LAST_PAGE, ATTACHMENT_NAME, ATTACHMENT_MESSAGE, READ_ATTACHMENT_TOOL
from computer_use.storage import Runs, Thread
from computer_use.tools.common import CallId

READ_ATTACHMENT = "read_attachment"


def attached(messages: list, name: str) -> dict | None:
    """The latest file of that name the user attached, as its message's block."""
    return next((block for message in reversed(messages) if from_user(message) and isinstance(message.content, list)
                 for block in message.content if isinstance(block, dict) and block.get("filename") == name), None)


def attachment_tool(store: Runs, thread: Thread) -> BaseTool:

    @tool(READ_ATTACHMENT, description=READ_ATTACHMENT_TOOL)
    async def read_attachment(
        name: Annotated[str, Field(description=ATTACHMENT_NAME)],
        call_id: CallId,
        state: Annotated[dict, InjectedState],
        message: Annotated[int | None, Field(ge=1, description=ATTACHMENT_MESSAGE)] = None,
        first_page: Annotated[int | None, Field(ge=1, description=ATTACHMENT_FIRST_PAGE)] = None,
        last_page: Annotated[int | None, Field(ge=1, description=ATTACHMENT_LAST_PAGE)] = None,
    ) -> ToolMessage:
        messages = state["messages"]
        if message is not None:
            messages = messages[message - 1:message]
        if (found := attached(messages, name)) is None:
            raise ToolException(f"Not executed: {notes.no_attachment(name, message)}")
        mime_type = found.get("mime_type")
        if mime_type not in MEDIA_TYPES:
            raise ToolException(f"Not executed: {notes.code_only(name)}")
        block, said = found, f"{name}:"
        if mime_type == PDF:
            pages = found["pages"]
            first = first_page or 1
            if last_page is not None and last_page < first:
                raise ToolException(f"Not executed: {notes.no_pages(first, last_page)}")
            if first > pages:
                raise ToolException(f"Not executed: {notes.past_end(name, pages)}")
            last = min(last_page or pages, pages, first + READ_PAGES - 1)
            if (first, last) != (1, pages):
                # The same pages can yield different bytes when saved. Key them by source and range.
                part = f"{found['file'].removesuffix('.pdf')}-{first}-{last}.pdf"
                if not await store.has_media(thread, part):
                    pdf = await store.get_media(thread, found["file"])
                    await store.put_media(thread, part, await asyncio.to_thread(pages_of, pdf, first, last))
                block = {**found, "file": part, "pages": last - first + 1}
            said = notes.attachment_pages(name, first, last, pages)
        return ToolMessage(content=[{"type": "text", "text": said}, block], tool_call_id=call_id, name=READ_ATTACHMENT)

    read_attachment.handle_tool_error = True
    return read_attachment
