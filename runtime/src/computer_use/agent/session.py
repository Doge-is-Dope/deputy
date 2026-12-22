"""A conversation while it has work: the main agent's turns, one at a time, and the tasks they start. It wakes for a
new turn when the user writes or a task ends. Each turn and task has its own log; a session's id is its first turn's
run id."""

import asyncio
import contextlib
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, AIMessageChunk, BaseMessage, HumanMessage, ToolMessage
from langchain_core.tools import BaseTool
from langgraph.graph.state import CompiledStateGraph

from computer_use.agent.failures import error_code
from computer_use.agent.background import COMPUTERS, REFUSED, USER, Background, Job, Pick, runtime_message
from computer_use.agent.handover import SessionMemory, task_tool
from computer_use.agent.blackboard import Blackboard
from computer_use.agent.history import Earlier, load_conversation
from computer_use.agent.inbox import Inbox
from computer_use.agent.subagent import MakeAgent, Result, Subagent
from computer_use.agent.trajectory import MAIN, Trajectory
from computer_use.config import RunChoices
from computer_use.middleware.chat import ChatMiddleware, Named, RestartingDraft, named_note
from computer_use.middleware.common import raise_if_stopped, retrying_failed_streams
from computer_use.middleware.context import CompactionMiddleware, main_fit
from computer_use.prompts import notes
from computer_use.replies import reply_text
from computer_use.streaming import Draft
from computer_use.tools.ask_user import ask_user
from computer_use.tools.attachments import attachment_tool
from computer_use.tools.conversations import conversation_tools
from computer_use.tools.plan import plan_tool
from computer_use.tools.tasks import handover_tools

# A safety limit only: a normal turn replies, or starts tasks and then replies.
MAIN_CALLS = 8


def unanswered(messages: list[BaseMessage]) -> list[ToolMessage]:
    """"Outcome unknown" results for calls a stopped turn left unanswered, since model APIs reject a call without one.
    The action is not sent again."""
    asked = next((index for index in range(len(messages) - 1, -1, -1) if isinstance(messages[index], AIMessage)), None)
    if asked is None:
        return []
    answered = {message.tool_call_id for message in messages[asked + 1:] if isinstance(message, ToolMessage)}
    return [
        ToolMessage(content=notes.UNKNOWN_RESULT, tool_call_id=call["id"], name=call["name"], status="error")
        for call in messages[asked].tool_calls
        if call["id"] not in answered
    ]


async def next_event(inbox: Inbox, background: Background) -> None:
    waits = [asyncio.ensure_future(inbox.wait(MAIN)), asyncio.ensure_future(background.wait())]
    try:
        await asyncio.wait(waits, return_when=asyncio.FIRST_COMPLETED)
    finally:
        for waiting in waits:
            waiting.cancel()


def final_answer(chunk: AIMessageChunk) -> bool:
    """Whether a stream chunk starts the final reply. Only OpenAI's Responses API marks a message's phase; other
    models' replies count as final once the session ends."""
    blocks = chunk.content if isinstance(chunk.content, list) else []
    return any(isinstance(block, dict) and block.get("phase") == "final_answer" for block in blocks)


async def speak(agent, messages: list[BaseMessage], config: dict, draft: Draft) -> dict:
    """Run the main agent's turn and return the state, as ainvoke would, streaming the model node's text (not
    subagents') into the draft."""
    state = {}
    stream = agent.astream({"messages": messages}, config, stream_mode=["messages", "values"])
    async with contextlib.aclosing(stream):
        async for mode, data in stream:
            if mode == "values":
                state = data
                continue
            chunk, metadata = data
            if not isinstance(chunk, AIMessageChunk) or metadata.get("langgraph_node") != "model":
                continue
            if final_answer(chunk):
                draft.answer(metadata["langgraph_checkpoint_ns"])
            draft.add(metadata["langgraph_checkpoint_ns"], chunk)
    raise_if_stopped()
    return state


MainAgent = Callable[[Sequence, Sequence], CompiledStateGraph]


@dataclass(frozen=True)
class Opening:
    """How a session begins. `computers` are ids the message names; `stored` is called once `media` is stored."""

    message: str
    computers: Sequence[str]
    earlier: Earlier
    media: Sequence[dict] = ()
    stored: Callable[[], Awaitable[None]] | None = None


class Session:
    """A conversation's main agent and its tasks while it has work. `resources` picks what each agent's tasks hold.
    `computers` lists the user's computers when a task may name one; each turn tells the main agent if it changed.
    `tools` are the main agent's own beyond the session's."""

    def __init__(
        self, main_agent: MainAgent, *, first: Trajectory, thread: str,
        agents: dict[type[Subagent], MakeAgent],
        resources: dict[str, Pick], named: Named | None,
        inbox: Inbox, draft: Draft, choices: RunChoices, models: tuple[str, str], memory: SessionMemory | None,
        project: str | None, watch: str, background: Background, blackboard: Blackboard, summary: BaseChatModel,
        computers: Callable[[], Awaitable[str | None]] | None = None, files: Sequence[str] = (),
        tools: Sequence[BaseTool] = (),
    ):
        self.files = files  # the attached files' names, for start_task to hand a computer task
        self.summary = summary  # writes the summary of a long conversation
        self.main_agent, self.thread, self.agents, self.watch = main_agent, thread, agents, watch
        self.resources, self.named, self.inbox, self.draft = resources, named, inbox, draft
        self.choices, self.models, self.memory, self.project = choices, models, memory, project
        self.id, self.first = first.run, first
        self.log: Trajectory | None = first  # the current turn's log
        self.turns = [first.run]
        self.background, self.blackboard = background, blackboard
        background.on_task = self.task_changed
        self.date = notes.today(choices.timezone)  # fixed for the session, appended after the rules
        self.idle: set[str] = set()  # ids of replies written while no task ran; only their task starts count
        self.messages: list[BaseMessage] = []
        self.tools: list = []
        self.own_tools = tools
        self.rules = False  # whether there are remembered rules to pass to tasks
        self.naming = False  # whether a task may name a computer: only while the list is given
        self.turning: asyncio.Task | None = None  # the user can stop it without stopping the tasks
        self.calls: set[asyncio.Future] = set()  # task tool calls in progress, which a stopped turn lets finish
        self.computers = computers
        self.told_computers: str | None = None  # the list the main agent last saw

    def current(self) -> Trajectory:
        """The current turn's log; tasks start only within a turn."""
        return self.log

    def show_plan(self) -> None:
        """Log the plan in the current turn. Between turns, the next turn shows it."""
        if self.log is not None:
            self.blackboard.show(self.log)

    def plan_written(self, revised: bool) -> None:
        self.show_plan()
        if revised:
            self.background.notify(notes.PLAN_UPDATED)

    def task_changed(self, job: Job, outcome: Result | BaseException | None) -> None:
        """An ended task's result lists the open steps no task is on. Only an agent knows when its work is done, so the
        runtime marks no step done."""
        if isinstance(outcome, tuple):
            left = self.blackboard.plan.view(self.background.on_steps())
            job.plan_note = notes.plan_left([step["id"] for step in left if step["status"] != "completed" and not step["tasks"]])
        self.show_plan()

    async def start(self, opening: Opening) -> None:
        """Open the session: close logs of tasks running when the runtime died, and add the user's message."""
        log = self.log
        log.note(f"Goal: {opening.message}\nWatch: {self.watch}\nRun: {log.run}", "goal")
        earlier = opening.earlier
        if unknown := unanswered(earlier.messages):
            log.note(f"The previous run stopped during {', '.join(r.name for r in unknown)}; whether it happened is unknown.",
                     "interrupted", tool=", ".join(r.name for r in unknown))
            for result in unknown:
                await log.input(result, MAIN)
        stopped = []
        for task in earlier.untold:
            if task["open"]:  # nothing runs it any more
                closing = Trajectory(log.store, task["run"])
                closing.end("stopped", "")
                await log.store.flush(task["run"])
            told = notes.stopped_by_user if task["by"] == USER else notes.task_stopped
            note = runtime_message(told(task["id"], task["agent"], task["goal"]), "task_stopped",
                                   id=task["id"], agent=task["agent"], record=task["run"])
            await log.input(note, MAIN)
            stopped.append(note)
        start = HumanMessage(
            content=[{"type": "text", "text": opening.message}, *opening.media] if opening.media else opening.message
        )
        start = await log.input(start, MAIN)
        if opening.stored is not None:  # a stop before this point leaves the user's uploads in place
            await log.store.flush(log.run)
            await opening.stored()
        self.messages = [*earlier.messages, *unknown, *stopped, start]
        if (note := await named_note(self.named, opening.computers)) is not None:
            self.messages.append(note)
            await log.input(note, MAIN)
        self.rules = await self.memory.recall() if self.memory is not None else False
        listed = await self.computers() if self.computers is not None else None
        self.told_computers = next((runtime["listed"] for message in reversed(earlier.messages)
                                    if (runtime := message.additional_kwargs.get("runtime", {})).get("event") == COMPUTERS),
                                   None)
        self.equip(bool(listed))

    def equip(self, naming: bool) -> None:
        """Set the main agent's tools. If `naming`, a task can name its computer."""
        tasks = [task_tool(kind, make, self.background, self.inbox, self.current, self.id, self.thread, self.memory,
                           self.resources.get(kind.agent)) for kind, make in self.agents.items()]
        self.naming = naming
        self.tools = [*handover_tools(tasks, self.background, self.inbox, with_rules=self.rules, with_computers=naming,
                                      files=self.files),
                      plan_tool(self.blackboard.plan, self.plan_written), ask_user,
                      attachment_tool(self.first.store, self.thread),
                      *conversation_tools(self.first.store, self.thread), *self.own_tools]

    async def open_turn(self) -> Trajectory:
        log = await Trajectory.open(self.first.store, self.first.listeners)
        computer_model, main_model = self.models
        log.start("", self.thread, computer_model, main_model, (), self.choices.approvals, self.project, self.id)
        log.uses(main_model, MAIN)
        self.turns.append(log.run)
        return log

    async def turn(self) -> None:
        """Run one main-agent turn in the current log, and end the log."""
        log = self.log
        self.inbox.log = log
        listed = await self.computers() if self.computers is not None else None
        if listed and listed != self.told_computers:
            note = runtime_message(listed, COMPUTERS, listed=listed)
            self.messages.append(note)
            await log.input(note, MAIN)
            self.told_computers = listed
        if bool(listed) != self.naming:  # without local computers: a second one was saved, or one removed, since
            self.equip(bool(listed))
        given = len(self.messages)
        chat = ChatMiddleware(log, self.inbox, self.background, given, self.draft, self.date, self.named, self.idle,
                              self.calls)
        compacting = CompactionMiddleware(log, self.summary, self.blackboard.plan, self.background)
        remembering = self.memory.middleware(log.run) if self.memory is not None else []
        # Order matters: the summary counts the messages chat brings in, and the request is fitted once memory and the
        # date are in the system prompt.
        agent = self.main_agent(self.tools, [
            *remembering, chat, compacting, main_fit(log.store, log.thread),
            retrying_failed_streams(), RestartingDraft(self.draft),
        ])
        config = {
            "recursion_limit": MAIN_CALLS * len(agent.get_graph().nodes) + 10,
            # LangSmith trace metadata.
            "configurable": {"thread_id": self.thread},
            "metadata": {"run": log.run},
        }
        state = await speak(agent, self.messages, config, self.draft)
        self.messages = state["messages"]
        for index in range(given, len(self.messages)):  # added by the graph without passing the logging hooks
            if self.messages[index].id not in log.recorded:
                self.messages[index] = await log.input(self.messages[index], MAIN)
        said = next((m for m in reversed(self.messages[given:]) if isinstance(m, AIMessage)), None)
        log.end("replied", reply_text(said).strip() if said is not None else "")
        self.draft.clear()  # same step as the turn's end, so the page never shows both or neither
        self.log = None

    async def run(self, opening: Opening) -> str:
        """Run until the session goes quiet; return the last reply. A stop or failure ends the turn and every task,
        then is re-raised."""
        try:
            await self.start(opening)
            while True:
                self.turning = asyncio.create_task(self.turn())
                try:
                    await self.turning
                except asyncio.CancelledError:
                    if asyncio.current_task().cancelling():  # the session was stopped, not only its turn
                        raise
                    await self.stopped()
                if not await self.woken():
                    break
                self.log = await self.open_turn()
                self.show_plan()
        except (asyncio.CancelledError, Exception) as error:
            await self.cut(error)
            for run in self.turns:
                with contextlib.suppress(Exception):  # keep the stop or error; the store logs flush errors
                    await self.first.store.flush(run)
            raise
        finally:
            self.draft.clear()  # also clears a draft left by a call that failed partway
            await asyncio.gather(*self.calls, return_exceptions=True)  # so no task starts after the stop
            await self.background.stop()
        for run in self.turns:  # a session ends once its turns' records are stored
            await self.first.store.flush(run)
        final = next((m for m in reversed(self.messages) if isinstance(m, AIMessage)), None)
        return reply_text(final).strip() if final is not None else ""

    async def woken(self) -> bool:
        """Wait for a user message or task news to wake the main agent. False once no task is running. A task the
        user stopped doesn't wake it; it hears at its next call."""
        while not (self.background.news or self.inbox.unread(MAIN)):
            if not self.background.running:
                return False
            await next_event(self.inbox, self.background)
        return True

    def stop_turn(self) -> bool:
        """Stop the current turn; its tasks keep running. False if no turn is running."""
        if self.turning is None or self.turning.done():
            return False
        self.turning.cancel()
        return True

    async def stopped(self) -> None:
        """End a turn the user stopped, keeping the partial reply with a note that the user stopped it. Only its words
        are kept: a hosted search cut off partway can't be sent back, so its record goes with it."""
        log = self.log
        await asyncio.gather(*self.calls, return_exceptions=True)  # let task tool calls finish and log
        if self.draft.text:
            await log.model(AIMessage(content=self.draft.text), MAIN, cut=True)
        await log.store.flush(log.run)  # read back below
        self.messages = await load_conversation(log.store, self.thread)
        for result in unanswered(self.messages):  # model APIs need each result right after its call
            await log.input(result, MAIN)
            self.messages.append(result)
        note = runtime_message(notes.REPLY_STOPPED_BY_USER, "reply_stopped")
        await log.input(note, MAIN)
        self.messages.append(note)
        log.end("cancelled", "")
        self.draft.clear()
        self.log = None

    async def cut(self, error: BaseException) -> None:
        """End the current turn, if any, as stopped or failed. The next session is told a reply was cut off, or that the
        model service refused the request."""
        log, stopped = self.log, isinstance(error, asyncio.CancelledError)
        if log is None:
            return
        if stopped and self.draft.text:
            await log.model(AIMessage(content=self.draft.text), MAIN, cut=True)
            note = runtime_message(notes.REPLY_STOPPED, "reply_stopped")
            await log.input(note, MAIN)
        # The next turn sends less (middleware.context). A model that does not exist (404) is no reason to.
        if not stopped and error_code(error) == "E-MODEL-REQUEST" and getattr(error, "status_code", None) != 404:
            await log.input(runtime_message(notes.REQUEST_REFUSED, REFUSED), MAIN)
        log.end("cancelled" if stopped else "error", "", None if stopped else error)
        self.log = None
