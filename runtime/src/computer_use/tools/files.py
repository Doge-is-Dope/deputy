"""send_file: a computer task gives the user a file from the computer. It is fetched from the task's exchange and kept in
the conversation's folder on the code runner, which the page downloads `sandbox:` links from; the link goes with the
task's result, built here so no model copies it."""

import hashlib
from typing import Annotated
from urllib.parse import quote

from langchain_core.tools import BaseTool, ToolException, tool
from pydantic import Field

from computer_use.dropoff import Exchange, NotTaken, NotYet, fetch
from computer_use.prompts import notes
from computer_use.sandbox import CodeRunner, CodeRunnerError

# In the conversation's folder on the code runner; a folder per content, so a name sent again never replaces a file an
# earlier link gives.
SENT_DIR = "computer"


def send_file_tool(exchange: Exchange, runner: CodeRunner, thread: str, sent: dict[str, str]) -> BaseTool:
    """The tool; each file it sends puts its link line in `sent` under its name, the latest file of a name kept."""

    @tool
    async def send_file(
        name: Annotated[str, Field(description="The file's name in the folder for the user, such as report.xlsx.")],
    ) -> str:
        """Send the user a file you saved in the folder for the user; the user gets a download link."""
        try:
            data = await fetch(exchange, thread, name)
            folder = f"{SENT_DIR}/{hashlib.sha256(data).hexdigest()[:8]}"
            await runner.put(thread, f"{folder}/{name}", data)
        except (NotTaken, NotYet) as error:
            raise ToolException(notes.not_sent(str(error))) from None
        except (CodeRunnerError, ValueError) as error:
            raise ToolException(notes.not_kept(error)) from None
        sent[name] = notes.sent_link(name, f"sandbox:/workspace/{thread}/{folder}/{quote(name, safe='')}")
        return notes.sent(name)

    send_file.handle_tool_error = True
    return send_file
