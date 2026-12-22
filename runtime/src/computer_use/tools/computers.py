"""The main agent's tool for making the user a Linux computer of this host's."""

from langchain_core.tools import BaseTool, ToolException, tool

from computer_use.computers import ComputerError
from computer_use.desktops import MAX_LOCAL, REFUSALS, Desktops
from computer_use.events import CREATE_LINUX_COMPUTER
from computer_use.prompts.computer import computer_created, not_created
from computer_use.prompts.main import create_linux_computer


def create_computer_tool(desktops: Desktops, user: str) -> BaseTool:
    """Saves it, not started: a task that names it starts it. The page reads its id and name from the artifact."""

    @tool(CREATE_LINUX_COMPUTER, description=create_linux_computer(MAX_LOCAL), response_format="content_and_artifact")
    async def create() -> tuple[str, dict]:
        try:
            made = await desktops.create_local(user)
        except ComputerError as error:
            raise ToolException(not_created(REFUSALS.get(error.reason, str(error)))) from None
        return computer_created(made.name, made.id), {"computer": {"id": made.id, "name": made.name}}

    create.handle_tool_error = True  # a refusal fails the call, not the run
    return create
