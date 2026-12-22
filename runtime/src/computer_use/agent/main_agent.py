"""The main agent, which talks with the user and hands work to other agents, and one run (session) of it. A run ends
once the main agent has replied, no task is running and no message is waiting."""

import contextlib
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from functools import partial

from langchain.agents import create_agent
from langchain_core.language_models import BaseChatModel

from computer_use.agent import title
from computer_use.dropoff import Attached
from computer_use.tools.coding import RunnerDropOff
from computer_use.agent.background import Background
from computer_use.agent.blackboard import Blackboard
from computer_use.agent.coding_agent import CodingAgent
from computer_use.agent.computer_agent import ComputerAgent, DesktopPicker
from computer_use.agent.history import Earlier, take_up
from computer_use.agent.inbox import Inbox
from computer_use.agent.models import MAIN_AGENT, build_chat_model, chosen, clamp, efforts, web_search
from computer_use.agent.plan import Plan
from computer_use.agent.session import Opening, Session
from computer_use.agent.subagent import MakeAgent, Subagent, TaskContext
from computer_use.agent.tracing import configure_tracing
from computer_use.agent.trajectory import MAIN, Listener, Trajectory
from computer_use.desktops import Desktops
from computer_use.config import Approvals, Choice, RunChoices, Settings
from computer_use.desktop.judge import ScreenJudge
from computer_use.memory import MemoryStore
from computer_use.middleware.memory import UserMemory
from computer_use.middleware.resume import ResumePaused
from computer_use.middleware.skills import SkillsMiddleware
from computer_use.prompts.computer import computers_named, listed_computers
from computer_use.prompts.main import main_prompt
from computer_use.sandbox import CodeRunner, CodeRunnerError
from computer_use.storage import Runs
from computer_use.tools.computers import create_computer_tool
from computer_use.streaming import Draft

SUBAGENTS: tuple[type[Subagent], ...] = (ComputerAgent, CodingAgent)


def main_agent(model: BaseChatModel, tools: Sequence, middleware: Sequence, search: dict | None = None):
    """The main agent for one turn. `middleware` runs after the skills middleware. `search` is the connection's hosted
    web search, if it has one."""
    hosted = [search] if search is not None else []
    return create_agent(
        model, [*tools, *hosted], system_prompt=main_prompt(bool(hosted)),
        middleware=[SkillsMiddleware(MAIN_AGENT), *middleware, *([ResumePaused()] if hosted else [])],
    )


@dataclass
class TurnResult:
    reply: str
    run: str


async def run_turn(
    settings: Settings,
    message: str,
    *,
    max_steps: int,
    desktops: Desktops,
    store: Runs,
    listeners: Sequence[Listener] = (),
    thread: str | None = None,
    computers: Sequence[str] = (),
    inbox: Inbox | None = None,
    draft: Draft | None = None,
    code_runner: CodeRunner | None = None,
    judge: ScreenJudge | None = None,
    choices: RunChoices = RunChoices(),
    titles: title.Titles | None = None,
    approvals: Callable[[], Approvals] | None = None,
    project: str | None = None,
    memory: MemoryStore | None = None,
    opened: Callable[[Session], None] | None = None,
    sent: float | None = None,
    media: Sequence[dict] = (),
    kept: Callable[[], Awaitable[None]] | None = None,
) -> TurnResult:
    """Answer a message, continuing `thread` if given (ValueError if it can't be). `computers` are ids of the saved
    computers the message names; the main agent decides whether and which one the work needs. Failure or
    cancellation stops the tasks and closes the log with usage, then raises. `max_steps` limits each task, `choices`
    fixes the session's models, and `approvals` is read at each step."""
    configure_tracing()
    earlier = await take_up(store, thread) if thread is not None else Earlier()
    main = chosen(settings, MAIN_AGENT, choices.agents)  # fixed for the whole session
    inbox = inbox if inbox is not None else Inbox()
    draft = draft if draft is not None else Draft()
    approvals = approvals if approvals is not None else lambda: choices.approvals
    log = await Trajectory.open(store, listeners)
    computer_model = chosen(settings, ComputerAgent.agent, choices.agents).model
    log.start(message, thread, computer_model, main.model, computers, choices.approvals, project, sent=sent)
    log.uses(main.model, MAIN)
    thread = thread or log.run
    if titles is not None:
        titles.start(log, thread)
    background = Background()
    blackboard = Blackboard(store, thread, log.run, Plan(), background)
    blackboard.add_turns(earlier.logs)
    uploads = [each for each in media if "filename" in each]
    attached = Attached(store, thread, earlier.logs, uploads)
    context = TaskContext(
        settings=settings, thread=thread, request=message, max_steps=max_steps, user=inbox, choices=choices,
        blackboard=blackboard, attached=attached,
    )
    picker = DesktopPicker(desktops, store.user)
    agents: dict[type[Subagent], MakeAgent] = {
        ComputerAgent: lambda log, taught, held, files: ComputerAgent(
            context, log, taught, held.desktop, approvals, judge, files, code_runner,
        ),
    }

    async def listed() -> str | None:
        """The user's saved computers that can connect, so the main agent can name one. None while there is one at
        most and this runtime makes no local computers, since the task then needs no name."""
        saved = await desktops.usable(store.user)
        if len(saved) < 2 and desktops.local is None:
            return None
        return listed_computers([(each.name, each.id, each.os) for each in saved])

    async def named(ids: Sequence[str]) -> str | None:
        saved = {each.id: each.name for each in await desktops.store.list(store.user)}
        found = [(saved[id], id) for id in dict.fromkeys(ids) if id in saved]
        return computers_named(found) if found else None

    # Offered even while the runner is down, so a coding task fails and says so rather than going to the desktop.
    if code_runner is not None:
        agents[CodingAgent] = lambda log, taught, _, __: CodingAgent(context, log, taught, code_runner)
    # A message that continues a conversation belongs to the project its first turn recorded.
    if earlier.logs:
        project = earlier.project
    remembering = (
        UserMemory(memory, store.user, project, thread, learn=choices.learn, use=choices.recall)
        if memory is not None else None
    )

    async def stored() -> None:
        """Once the message and files are stored: delete the uploads and put the files in the coding agent's folder."""
        if kept is not None:
            await kept()
        if code_runner is not None and uploads:
            with contextlib.suppress(CodeRunnerError):  # a coding task will report the runner is down
                await attached.place(RunnerDropOff(code_runner))

    model = build_chat_model(main, settings, stream=True)
    session = Session(
        partial(main_agent, model, search=web_search(main.model)), first=log, thread=thread,
        agents=agents, resources={ComputerAgent.agent: picker.pick},
        named=named, computers=listed, files=attached.names(),
        inbox=inbox, draft=draft, choices=choices,
        models=(computer_model, main.model), memory=remembering, project=project,
        watch=settings.web_url, background=background, blackboard=blackboard,
        summary=build_chat_model(Choice(main.model, clamp("low", efforts(main.model))), settings),
        tools=[create_computer_tool(desktops, store.user)] if desktops.local_on() else [],
    )
    if opened is not None:  # lets the caller stop the turn or a single task
        opened(session)
    try:
        reply = await session.run(Opening(message, computers, earlier, media, stored if media else None))
    finally:
        picker.release()
    return TurnResult(reply, log.run)

