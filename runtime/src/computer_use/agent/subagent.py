"""Base class for the agents the main agent hands tasks to."""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any, ClassVar

from langchain.agents import create_agent
from langchain.agents.middleware import AgentMiddleware, ModelCallLimitMiddleware
from langchain_core.messages import HumanMessage

from computer_use.agent.inbox import Inbox
from computer_use.dropoff import Attached
from computer_use.middleware.common import raise_if_stopped, retrying_failed_streams
from computer_use.middleware.subagent import closing, HandOverAtLimit, SubagentMiddleware, task_fit
from computer_use.agent.trajectory import Trajectory
from computer_use.config import RunChoices, Settings
from computer_use.agent.blackboard import Blackboard, Board
from computer_use.agent.history import action_lines
from computer_use.prompts import notes
from computer_use.storage import MAIN
from computer_use.tools.plan import task_tools

# How a task ended: "replied" (on its own, calling no tool or only finish_step with a reply), "step_limit" (its last
# allowed call still asked for a tool; it leaves a hand-over), "error" (what it works on was unusable), or an
# agent-specific reason.
StopReason = str

# The content the main agent reads, and what the log keeps for later tasks' blackboards.
Result = tuple[list[dict], dict]


# Builds a task's agent from its log, remembered rules, held resource (None if it holds nothing) and the attached
# files start_task named.
MakeAgent = Callable[[Trajectory, str, Any, Sequence[str]], "Subagent"]


@dataclass(frozen=True)
class TaskContext:
    settings: Settings
    thread: str
    request: str  # every task quotes it verbatim
    max_steps: int  # model calls per task
    user: Inbox
    choices: RunChoices
    blackboard: Blackboard
    attached: Attached  # the conversation's attachments


class Subagent:
    agent: ClassVar[str]  # its name in the settings and in start_task
    name: ClassVar[str]  # what its result calls it
    about: ClassVar[str]  # its line in start_task's description

    def __init__(self, context: TaskContext, log: Trajectory, taught: str):
        self.context = context
        self.log = log
        self.stop_reason: StopReason | None = None  # None until its task has ended
        self.taught = taught  # its remembered rules, in full
        self.task_id = ""  # set once it runs

    async def run(self, task: str, told: Inbox) -> Result:
        raise NotImplementedError

    async def steps(self) -> list[str]:
        return action_lines(await self.log.store.events(self.log.run))

    def words(self) -> list[str]:
        """The user's messages so far, verbatim: the request and later ones the main agent has read."""
        return [self.context.request, *(message.text for message in self.context.user.read(MAIN))]

    def opening(self, task: str, board: Board) -> str:
        return notes.opening(task, self.words(), board.text, self.taught)

    async def invoke(
        self, model, tools: list, prompt: str, guard: SubagentMiddleware, start: HumanMessage,
        middleware: Sequence[AgentMiddleware] = (),
    ) -> str:
        """Run until the agent replies or is stopped; return its reply or its hand-over at the limit, and set
        `stop_reason`. Middleware order: `guard`, the agent's own, the hand-over, fitting the request, the call limit
        (one above the task's, leaving room for the hand-over), then stream retries."""
        handover = HandOverAtLimit(self.context.max_steps, self.log)
        stack = [
            guard, *middleware, handover, task_fit(),
            ModelCallLimitMiddleware(run_limit=self.context.max_steps + 1, exit_behavior="end"),
            retrying_failed_streams(),
        ]
        shared = task_tools(self.context.blackboard, self.task_id, guard.inbox, self.log)
        agent = create_agent(model, [*tools, *shared], system_prompt=prompt, middleware=stack)
        config = {
            # A safety limit only: each model call passes every node once, and the call limit ends the task first.
            "recursion_limit": (self.context.max_steps + 1) * len(agent.get_graph().nodes) + 10,
            # LangSmith trace metadata.
            "metadata": {"run": self.log.run},
        }
        state = await agent.ainvoke({"messages": [start]}, config)
        raise_if_stopped()
        # The graph adds the call limit's closing message itself, bypassing the logging hooks.
        for message in state["messages"][1:]:
            if message.id not in self.log.recorded:
                await self.log.input(message)
        # The last message may be the runtime's (the call limit's or the guard's), not the agent's.
        own = guard.last
        if handover.asked:
            self.stop_reason = "step_limit"
        elif guard.stopped is not None:
            self.stop_reason = guard.stopped
        else:
            self.stop_reason = "replied"
        if self.stop_reason not in ("replied", "step_limit") or own is None:
            return ""
        return closing(own) or own.text.strip()

    def how(self) -> str:
        """How the task ended, as text for the main agent."""
        raise NotImplementedError

    async def result(self, reply: str, after: str = "", content: Sequence[dict] = ()) -> Result:
        """The report (including `after`) then `content` for the main agent, and an artifact the model doesn't see for
        later tasks' blackboards."""
        actions = await self.steps()
        report = {"type": "text", "text": notes.report(self.name, self.how(), reply, actions, after)}
        return [report, *content], {"stop_reason": self.stop_reason, "reply": reply, "actions": actions}
