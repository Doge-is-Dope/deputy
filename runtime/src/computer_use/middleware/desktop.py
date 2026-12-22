"""A desktop task's guard: holds steps for approval, stops stuck, declined or disconnected tasks, waits while the user
has control, and re-observes after a takeover or reconnect."""

import asyncio
from typing import Literal

from langchain.agents.middleware import hook_config
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from computer_use.agent.inbox import SUBAGENT, Inbox
from computer_use.agent.trajectory import Trajectory
from computer_use.desktop.control import Control
from computer_use.desktop.executor import Disconnected, Executor
from computer_use.events import NoteCode
from computer_use.middleware.approvals import Confirmations
from computer_use.middleware.subagent import SubagentMiddleware
from computer_use.prompts import notes
from computer_use.prompts.computer import (
    BATCHED, DECIDE_AGAIN, EARLIER_FAILED, SCREEN_NOW, disconnected_for, user_had_control,
)
from computer_use.tools.common import not_executed
from computer_use.tools.desktop import content

# Why this guard ended a task: STOP_REPEATS unchanged repeats (desktop.executor), no reconnect, or MAX_DECLINES
# declined steps (middleware.approvals).
Stop = Literal["stuck", "disconnected", "declined"]


class Turn:
    """One reply's calls, run in order. Once one fails or doesn't run, the rest don't run either."""

    def __init__(self, calls: list[dict]):
        loop = asyncio.get_running_loop()
        self.ok = {call["id"]: loop.create_future() for call in calls}
        self.before = dict(zip(self.ok, [None, *self.ok]))  # call id -> previous call's id

    async def ready(self, call: dict) -> bool:
        """Wait for the previous call; whether every earlier one succeeded."""
        before = self.before.get(call["id"])
        return before is None or await self.ok[before]

    def finish(self, call: dict, ok: bool) -> None:
        if (done := self.ok.get(call["id"])) is not None and not done.done():
            done.set_result(ok)


class DesktopMiddleware(SubagentMiddleware):
    """Subclasses SubagentMiddleware rather than running beside it: main-agent messages must fold into a fresh screen
    before plain steering reads them, and a held step's refusal must be logged like any result. Before-model hooks run
    in stack order but tool wrappers nest first-outermost, so no order of two middleware gets both right."""

    def __init__(
        self,
        executor: Executor,
        control: Control,
        log: Trajectory,
        web_url: str,  # where the user watches and takes over
        confirm: Confirmations,
        inbox: Inbox,
        desktop: str,  # its name, for disconnect notes
    ):
        super().__init__(log, inbox)
        self.executor = executor
        self.desktop = desktop
        self.control = control
        self.web_url = web_url
        self.confirm = confirm
        self.turn: Turn | None = None

    @hook_config(can_jump_to=["end"])
    async def abefore_model(self, state, runtime) -> dict | None:
        """End a stuck or repeatedly declined task. Wait for the desktop, then show a fresh screen with anything the main
        agent said meanwhile."""
        if self.closes():
            return {"jump_to": "end"}
        if self.executor.stuck:
            return await self.stop(f"Stopped: the last {self.executor.repeats} actions did not change the screen.", "stuck",
                             count=self.executor.repeats)
        if self.confirm.exhausted:
            return await self.stop(f"Stopped: the user declined {self.confirm.declined} of its steps.", "declined",
                             count=self.confirm.declined)
        changes: list[str] = []
        if ended := await self.wait(changes):
            return ended
        if not changes and not self.executor.unshown:
            return await super().abefore_model(state, runtime)
        sent = self.inbox.take(SUBAGENT)
        self.executor.clear_unchanged()
        note = " ".join([*changes, DECIDE_AGAIN]) if changes else SCREEN_NOW
        if sent:
            note = f"{notes.told([each.text for each in sent])}\n\n{note}"
        message = HumanMessage(content=content(await self.executor.observe(note)))
        await self.log.input(message)
        return {"messages": [message]}

    @hook_config(can_jump_to=["model"])
    async def aafter_model(self, state, runtime) -> dict | None:
        message = state["messages"][-1]
        self.turn = Turn(message.tool_calls) if isinstance(message, AIMessage) else None
        return await super().aafter_model(state, runtime)

    async def awrap_tool_call(self, request, handler):
        call, turn, ok = request.tool_call, self.turn, False
        try:
            if not await turn.ready(call):
                result = not_executed(call, EARLIER_FAILED, "earlierFailed")
            elif len(turn.ok) > 1 and (call.get("args") or {}).get("needs_confirmation") is True:
                result = not_executed(call, BATCHED, "batched")
            else:
                result = await super().awrap_tool_call(request, handler)
                ok = getattr(result, "status", "success") != "error"
                return result
            await self.log.action(call, result)
            return result
        finally:  # a cancelled or failed call releases the later ones, which then don't run
            turn.finish(call, ok)

    async def wait(self, changes: list[str]) -> dict | None:
        """Wait until the desktop is the agent's: for a reconnect (first, so a lost desktop ends the task whoever has
        control), then while the user has control, rechecking the desktop after. Notes each wait in the log and
        `changes`; returns the task's end if the desktop is gone."""
        try:
            await self.reconnect(changes)
            if self.control.read().owner == "user":
                self.log.note(
                    f"The user has control. Return it on {self.web_url} or run `computer-use return`.",
                    "userControl",
                )
            held = await self.control.wait_for_agent()
            if held is not None:
                self.log.note(f"Control returned after {held:.0f}s; re-observing.", "controlReturned", seconds=held)
                changes.append(user_had_control(held))
                await self.reconnect(changes)
        except Disconnected as gone:
            return await self.stop(f"Stopped: {gone}.", "disconnected", seconds=gone.seconds)
        return None

    async def reconnect(self, changes: list[str]) -> None:
        """Wait for a disconnected desktop, noting it in the log and `changes`; raises Disconnected if it isn't back in
        time."""
        if (await self.executor.computer.status()).connected:
            return
        self.log.note(f"{self.desktop} is disconnected; waiting for it to reconnect.", "disconnected")
        # None if it came back between the two checks; the reconnect is still logged.
        lost = await self.executor.wait_for_connection() or 0.0
        self.log.note(f"{self.desktop} reconnected after {lost:.0f}s; re-observing.", "reconnected", seconds=lost)
        changes.append(disconnected_for(self.desktop, lost))

    async def stop(self, summary: str, reason: Stop, **data) -> dict:
        """End the task with a runtime message, so the task has no reply."""
        self.stopped = reason
        codes: dict[Stop, NoteCode] = {"stuck": "stuck", "disconnected": "gone", "declined": "declined"}
        self.log.note(summary, codes[reason], **data)
        message = AIMessage(content=summary)
        await self.log.input(message)
        return {"messages": [message], "jump_to": "end"}

    async def held(self, request) -> ToolMessage | None:
        return await self.confirm.check(request)
