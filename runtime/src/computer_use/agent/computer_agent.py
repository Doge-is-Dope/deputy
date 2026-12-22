"""The computer-use agent, and how each of its tasks picks and holds one of the user's desktops."""

import time
from collections.abc import Awaitable, Callable, Iterable, Sequence
from dataclasses import dataclass, field

from langchain.agents.middleware import AgentMiddleware
from langchain_core.messages import HumanMessage
from langchain_core.tools import BaseTool

from computer_use.agent.background import Refusal
from computer_use.agent.inbox import SUBAGENT, Inbox
from computer_use.agent.models import MAIN_AGENT, build_chat_model, chosen
from computer_use.agent.review import Verdict, action_records, review_step
from computer_use.agent.subagent import Result, Subagent, TaskContext
from computer_use.agent.trajectory import Trajectory
from computer_use.computers import ComputerError
from computer_use.config import Approvals
from computer_use.desktop.control import DesktopBusy, RunLock, release_input
from computer_use.desktop.executor import ActionResult, Executor
from computer_use.desktop.judge import ScreenJudge
from computer_use.desktops import Desktop, Desktops, wait_connected
from computer_use.dropoff import Exchange, NotTaken, NotYet
from computer_use.middleware.approvals import MAX_DECLINES, Confirmations
from computer_use.middleware.desktop import DesktopMiddleware
from computer_use.middleware.files import FilesMiddleware
from computer_use.middleware.skills import SkillsMiddleware
from computer_use.native import HostError
from computer_use.native.execution import Commands
from computer_use.prompts import notes
from computer_use.prompts.computer import (
    ABOUT, FIRST_SCREEN, LAST_SCREEN, computer_in_use, desktop_busy, desktop_offline, no_computer, no_such_computer,
    several_computers, stopped, system_prompt, typed_on,
)
from computer_use.prompts.review import review_context
from computer_use.sandbox import CodeRunner
from computer_use.storage import MAIN
from computer_use.storage.desktops import SealError
from computer_use.tools.common import image_block
from computer_use.tools.desktop import content, desktop_tools, takeover_tool
from computer_use.tools.files import send_file_tool
from computer_use.tools.native import BROWSER_PREFIX, browser_tools, command_tools


# The host lists its browser tools only once their server has started, which can take seconds after the host starts.
LIST_SECONDS = 35


def text_entry_screens(events: Iterable[dict], limit: int = 2) -> list[tuple[int, str]]:
    """Recent full screens before text entry, for the hand-over: typing a filename and clicking Save in one batch
    otherwise hides the save dialog from the main agent. Zooms never replace the full screen. Action numbers count
    from the task's start, as in its action summary."""
    screen = None
    number = 0
    checkpoints: list[tuple[int, str]] = []
    for event in events:
        if event.get("agent") == MAIN:
            continue
        if event["type"] == "input":
            blocks = event.get("message", {}).get("data", {}).get("content", [])
            if isinstance(blocks, list):
                for block in blocks:
                    if isinstance(block, dict) and block.get("type") == "image" and block.get("file"):
                        screen = block["file"]
        elif event["type"] == "action":
            number += 1
            typing = event["tool"] == "type" or (
                event["tool"] == "computer_batch"
                and any(step.get("action") == "type" for step in event["args"].get("actions", []))
            )
            if typing and screen:
                checkpoints = [(n, name) for n, name in checkpoints if name != screen]
                checkpoints.append((number, screen))
            if event.get("screenshot") and event["tool"] != "zoom":
                screen = event["screenshot"]
    return checkpoints[-limit:] if limit > 0 else []


class ComputerAgent(Subagent):
    agent = "computer"
    name = "computer-use agent"
    about = ABOUT

    def __init__(
        self,
        context: TaskContext,
        log: Trajectory,
        taught: str,
        desktop: Desktop,
        approvals: Callable[[], Approvals],
        judge: ScreenJudge | None = None,
        files: Sequence[str] = (),
        runner: CodeRunner | None = None,
    ):
        super().__init__(context, log, taught)
        self.files = files  # attached files start_task named, to put on the computer first
        self.runner = runner  # keeps the files the task sends; None: it sends none
        self.sent: dict[str, str] = {}  # by name, a line with the link of the latest file of that name the task sent
        self.desktop = desktop
        self.computer = desktop.computer
        self.os = desktop.os
        self.control = desktop.control
        self.judge = judge
        self.windows = desktop.tools if context.choices.commands else None
        # Read per step, so a change the user makes mid-run applies.
        self.approvals = approvals

    async def run(self, task: str, told: Inbox) -> Result:
        """Run a task and capture a final screen for the main agent to check."""
        try:
            reply, after = await self._run(task, told)
        except ComputerError as error:
            self.stop_reason = "error"
            self.log.note(f"Stopped: the desktop could not be used: {error}", "unusable")
            reply, after = "", ActionResult(False, f"No screenshot: {error}")
        screens = []
        for number, file in text_entry_screens(await self.log.store.events(self.log.run)):
            screens += [{"type": "text", "text": typed_on(number)}, {"type": "image", "file": file, "mime_type": "image/png"}]
        screens.append({"type": "text", "text": after.text})
        if after.frame is not None:
            screens.append(image_block(after.frame.png))
        return await self.result(reply, notes.sent_files(list(self.sent.values())), content=screens)

    def how(self) -> str:
        return stopped(self.stop_reason, self.context.max_steps, MAX_DECLINES)

    async def records(self) -> list[str]:
        """Every action any agent sent in this conversation."""
        runs = await self.log.store.runs(self.context.thread)
        return [
            record for each in runs
            for record in action_records(await self.log.store.events(each.id, messages=False))
        ]

    async def _run(self, task: str, told: Inbox) -> tuple[str, ActionResult]:
        board = await self.context.blackboard.read(self.task_id)
        today = notes.today(self.context.choices.timezone)
        text = f"{self.opening(task, board)}\n\n{today}"
        settings, agents = self.context.settings, self.context.choices.agents
        reviewer = chosen(settings, MAIN_AGENT, agents)

        async def review(step: str, png: bytes | None) -> Verdict:
            """Auto review with the main agent's model. A delete or overwrite target it names must appear in the
            user's messages or in input an agent sent."""
            sent = [message.text for message in told.read(SUBAGENT)]
            context = review_context(text, sent, await self.steps())
            sources = [*self.words(), *sent, *board.requests, *await self.records()]
            return await review_step(build_chat_model(reviewer, settings), context, step, png, sources)

        executor = Executor(self.computer, self.control, self.judge)  # fresh per task, so nothing carries over
        try:
            guard = self._guard(executor, told, review)
            if await guard.wait([]) is not None:  # before the files, which move only while the desktop is the agent's
                self.stop_reason = guard.stopped
                return "", await self._after(executor)
            if self.windows is not None:
                await self.windows.start()
            exchange = self.desktop.exchange(self.context.choices.commands)
            middleware: list[AgentMiddleware] = [SkillsMiddleware(self.agent, os=self.os)]
            try:
                files, sends = await self._files(exchange)
            except NotYet as error:  # as when Windows is still signing in
                files, sends = notes.files_later(str(error), self.files), self.runner is not None

                async def move() -> str:
                    return (await self._files(exchange))[0]

                middleware.append(FilesMiddleware(move, self.log))
            tools = self._tools(executor, await self._host_tools())
            if sends:
                tools.append(send_file_tool(exchange, self.runner, self.context.thread, self.sent))
            opening = "\n\n".join(part for part in (text, files, FIRST_SCREEN) if part)
            start = HumanMessage(content=content(await executor.observe(opening)))
            await self.log.input(start)
            choice = chosen(settings, self.agent, agents)
            self.log.uses(choice.model, name=self.agent)
            self.log.uses(reviewer.model, MAIN)  # auto review's tokens are priced as the main agent's
            reply = await self.invoke(
                build_chat_model(choice, settings),
                tools,
                system_prompt(any(tool.name.startswith(BROWSER_PREFIX) for tool in tools), self.os), guard, start,
                middleware=middleware,
            )
            return reply, await self._after(executor)
        finally:  # release any keys or buttons the task left held down
            await release_input(self.control, self.computer, "agent")
            if self.windows is not None:
                await self.windows.close()

    async def _files(self, exchange: Exchange) -> tuple[str, bool]:
        """Puts the attached files start_task named on the computer; what the agent is told of them and of where to
        save a file for the user, and whether it can send one. NotYet while files can't move: called again, it puts
        only those not there."""
        sends = self.runner is not None
        sending = notes.no_send(notes.NO_RUNNER)
        if sends:
            try:
                sending = notes.send_folder(await exchange.folder(self.context.thread))
            except NotTaken as error:
                sending, sends = notes.no_send(str(error)), False
        attached = notes.files_for_task(*await self.context.attached.place(exchange, self.files)) if self.files else ""
        return "\n\n".join(part for part in (attached, sending) if part), sends

    async def _host_tools(self) -> list[dict]:
        """The Windows host's tools, or none if it doesn't answer."""
        if self.windows is None:
            return []
        try:
            return await self.windows.channel.tools(timeout=LIST_SECONDS)
        except HostError:
            return []

    def _guard(self, executor: Executor, told: Inbox,
               review: Callable[[str, bytes | None], Awaitable[Verdict]]) -> DesktopMiddleware:
        """What holds, stops and re-observes around a task's tools."""
        confirm = Confirmations(self.desktop.approvals, self.control, executor, self.log, review,
                                lambda: self.approvals() == "auto")
        return DesktopMiddleware(executor, self.control, self.log, self.context.settings.web_url, confirm, told,
                                 self.desktop.spec.name)

    def _tools(self, executor: Executor, listed: list[dict]) -> list[BaseTool]:
        """A task's tools; `listed` are its Windows host's own."""
        commands = Commands(self.windows, executor) if self.windows else None
        native = [*command_tools(commands), *browser_tools(listed, commands)] if commands else []

        def announce(reason: str) -> None:
            self.log.note(f"Agent requests a takeover: {reason}\nOpen {self.context.settings.web_url}", "takeoverRequested")

        return [*desktop_tools(executor), *native, takeover_tool(self.control, self.computer, announce)]

    async def _after(self, executor: Executor) -> ActionResult:
        try:
            return await executor.observe(LAST_SCREEN)
        except ComputerError as error:
            return ActionResult(False, f"No screenshot: {error}")


@dataclass
class DesktopPicker:
    """Picks a task's desktop: the one its hand-over names, else the only saved one that can connect. If several can
    and none is named, the agent is told which; if none, whether it can create one. Each desktop runs one task at a
    time; different desktops run in parallel."""

    desktops: Desktops
    user: str = ""
    _held: dict[str, "DesktopResource"] = field(default_factory=dict, init=False)

    async def pick(self, named: str | None) -> "DesktopResource | Refusal":
        if named is not None:  # one that can't connect says why when it is tried
            if await self.desktops.store.get(self.user, named) is None:
                return no_such_computer(named), "disconnected"
            id = named
        elif len(saved := await self.desktops.usable(self.user)) == 1:  # connected when the task first needs it
            id = saved[0].id
        elif saved:
            return several_computers([(each.name, each.id) for each in saved]), "disconnected"
        else:
            return no_computer(self.desktops.local_on()), "disconnected"
        return self._held.setdefault(id, DesktopResource(self.desktops, self.user, id))

    def release(self) -> None:
        """Release desktops held by tasks that never ran or ended without releasing them."""
        for each in self._held.values():
            each.release()


@dataclass
class DesktopResource:
    """A desktop held by a running task. Acquiring takes its run lock, which the task keeps until it ends, and
    connects it unless it is already connected with its saved settings."""

    desktops: Desktops
    user: str
    id: str
    desktop: Desktop | None = field(default=None, init=False)  # set once acquire has it ready
    lock: RunLock | None = field(default=None, init=False)

    def in_use(self, task: str, since: float) -> Refusal:
        return computer_in_use(task, time.time() - since), "computerInUse"

    async def acquire(self, run: str) -> Refusal | None:
        lock = self.desktops.lock(self.user, self.id)
        try:
            lock.acquire(run)
        except DesktopBusy as busy:
            return desktop_busy(None if busy.since is None else time.time() - busy.since), "desktopBusy"
        self.lock = lock
        try:
            refused = await self._ready()
        except BaseException:
            self.release()
            raise
        if refused is not None:
            self.release()
        return refused

    async def _ready(self) -> Refusal | None:
        """Runs under the lock, so no other conversation connects at once. Waits only for a desktop it connects itself;
        one already connected but down, or whose sign-in failed, is reported at once unless it starts again
        (Desktops.needs_start)."""
        desktop = await self.desktops.get(self.user, self.id)
        connecting = desktop is None or desktop.spec != await self.desktops.store.get(self.user, self.id) \
            or await self.desktops.needs_start(desktop)
        if connecting:
            try:
                desktop = await self.desktops.connect(self.user, self.id)
            except (LookupError, ComputerError, SealError) as error:
                return desktop_offline(str(error)), "disconnected"
        self.desktop = desktop
        status = await (wait_connected(desktop) if connecting else desktop.computer.status())
        return None if status.connected else (desktop_offline(f"{desktop.spec.name}: {status.detail}"), "disconnected")

    def name(self) -> str:
        return self.desktop.spec.name if self.desktop is not None else ""

    def taken_by(self, run: str) -> None:
        self.lock.name(run)

    def release(self) -> None:
        lock, self.lock = self.lock, None
        if lock is not None and lock.held:
            lock.release()


