"""The main agent's task tools: start_task, tell_task and stop_task."""

from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from typing import Annotated, Literal

from langchain_core.messages import ToolMessage
from langchain_core.tools import BaseTool, InjectedToolArg, tool
from pydantic import Field, WithJsonSchema

from computer_use.agent.background import MAX_TASKS, Background
from computer_use.agent.inbox import Inbox
from computer_use.prompts import notes
from computer_use.prompts.main import AGENT, BRIEF, COMPUTER, FILES, STEPS, TITLE, start_task
from computer_use.storage import MAIN
from computer_use.tools.common import CallId, not_executed

START_TASK = "start_task"
TELL_TASK = "tell_task"
STOP_TASK = "stop_task"
RULES = "The ids of the remembered rules that apply to this task, for its agent to follow; none if none apply."


@dataclass(frozen=True)
class TaskRequest:
    """What start_task was given for one task."""

    title: str
    task: str
    rules: Sequence[str] = ()  # remembered rules' ids
    steps: Sequence[str] = ()  # plan steps' ids
    call_id: str = ""
    computer: str | None = None  # a saved computer's id
    files: Sequence[str] = ()  # attached files to open on the computer, by name


@dataclass(frozen=True)
class TaskTool:
    """An agent start_task hands tasks to; `start` returns the call's result."""

    agent: str
    about: str
    start: Callable[[TaskRequest], Awaitable[str | ToolMessage]]


def handover_tools(
    tasks: Sequence[TaskTool], background: Background, user: Inbox, *, with_rules: bool = False,
    with_computers: bool = False, files: Sequence[str] = (),
) -> list[BaseTool]:
    tools = [handover_tool(tasks, with_rules=with_rules, with_computers=with_computers, files=files)]

    # Async: a sync tool would run on a worker thread, but a task's inbox belongs to the event loop.
    @tool(TELL_TASK)
    async def tell_task(
        task_id: Annotated[str, Field(description="The task's id, as handing it over returned it.")],
        message: Annotated[str, Field(description="What changes, in your words.")],
        *,
        call_id: CallId,
    ) -> str | ToolMessage:
        """Tell a running background task something, such as what the user changed. It reads it before its next
        step, along with what the user said since it last heard from them, word for word. The call ends your turn, as
        start_task does, so say what you need to say with it."""
        job = background.jobs.get(task_id)
        if job is None:
            return not_executed({"id": call_id, "name": TELL_TASK}, notes.no_task(task_id), "noTask")
        said = [sent.text for sent in user.read(MAIN)[job.heard:]]
        job.heard += len(said)
        job.answer = message
        background.tell(task_id, message + notes.since_heard(said))
        return notes.TOLD

    @tool(STOP_TASK)
    async def stop_task(
        task_id: Annotated[str, Field(description="The task's id, as handing it over returned it.")],
        *,
        call_id: CallId,
    ) -> str | ToolMessage:
        """Stop a running background task. It stops at once; whatever its current step was doing may or may not have
        happened."""
        if task_id not in background.jobs:
            return not_executed({"id": call_id, "name": STOP_TASK}, notes.no_task(task_id), "noTask")
        await background.stop(task_id)
        return notes.TASK_STOPPED_BY_YOU

    tools += [tell_task, stop_task]
    for each in tools:  # a refused call fails the call, not the run
        each.handle_tool_error = True
    return tools


def handover_tool(
    tasks: Sequence[TaskTool], *, with_rules: bool, with_computers: bool = False, files: Sequence[str] = (),
) -> BaseTool:
    """start_task, taking rule ids only `with_rules`, a computer only `with_computers`, and attached files only when
    the conversation has `files`, by their names."""
    starts = {each.agent: each.start for each in tasks}
    # An enum even for one agent, which would otherwise come out as a const.
    Agent = Annotated[Literal[tuple(starts)], WithJsonSchema({"type": "string", "enum": list(starts)})]
    # Injected arguments stay out of the schema, so the model isn't offered one it can't use.
    Rules = Annotated[list[str] | None, Field(description=RULES) if with_rules else InjectedToolArg]
    Computer = Annotated[str | None, Field(description=COMPUTER) if with_computers else InjectedToolArg]
    Named = Annotated[Literal[tuple(files)], WithJsonSchema({"type": "string", "enum": list(files)})] if files else str
    Files = Annotated[list[Named] | None, Field(description=FILES) if files else InjectedToolArg]

    async def hand_task(
        agent: Annotated[Agent, Field(description=AGENT)],
        title: Annotated[str, Field(description=TITLE)],
        task: Annotated[str, Field(description=BRIEF)],
        steps: Annotated[list[str] | None, Field(description=STEPS)] = None,
        rules: Rules = None,
        computer: Computer = None,
        files: Files = None,
        *,
        call_id: CallId,
    ) -> str | ToolMessage:
        return await starts[agent](TaskRequest(title, task, rules or (), steps or (), call_id, computer, files or ()))

    description = start_task(MAX_TASKS, [(each.agent, each.about) for each in tasks])
    return tool(START_TASK, description=description)(hand_task)
