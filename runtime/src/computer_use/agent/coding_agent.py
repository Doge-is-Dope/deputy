"""Coding tasks, run in the conversation's folder on the isolated code runner, where files persist across tasks."""

from langchain_core.messages import HumanMessage

from computer_use.agent.inbox import Inbox
from computer_use.middleware.skills import SkillsMiddleware
from computer_use.middleware.subagent import SubagentMiddleware
from computer_use.agent.models import build_chat_model, chosen
from computer_use.agent.subagent import Result, Subagent, TaskContext
from computer_use.agent.trajectory import Trajectory
from computer_use.sandbox import CodeRunner, CodeRunnerError
from computer_use.prompts import notes
from computer_use.tools.coding import RunnerDropOff, coding_tools
from computer_use.prompts.coding import ABOUT, CODING_PROMPT, working_folder, runner_unusable, stopped


class CodingAgent(Subagent):
    agent = "coding"
    name = "coding agent"
    about = ABOUT

    def __init__(self, context: TaskContext, log: Trajectory, taught: str, runner: CodeRunner):
        super().__init__(context, log, taught)
        self.runner = runner

    async def run(self, task: str, told: Inbox) -> Result:
        reason = ""
        try:
            if not (status := await self.runner.status()).connected:
                raise CodeRunnerError(status.detail)
            # The latest file of every name, under the folder's attachments/.
            files = notes.files_for_task(*await self.context.attached.place(RunnerDropOff(self.runner)))
            opening = self.opening(task, await self.context.blackboard.read(self.task_id))
            folder = f"/workspace/{self.context.thread}"
            start = HumanMessage(content="\n\n".join(part for part in (opening, working_folder(folder), files) if part))
            await self.log.input(start)
            choice = chosen(self.context.settings, self.agent, self.context.choices.agents)
            self.log.uses(choice.model, name=self.agent)
            reply = await self.invoke(
                build_chat_model(choice, self.context.settings),
                coding_tools(self.runner, self.context.thread, self.log.run),
                CODING_PROMPT, SubagentMiddleware(self.log, told), start, middleware=[SkillsMiddleware(self.agent)],
            )
        except CodeRunnerError as error:
            self.stop_reason = "error"
            self.log.note(f"Stopped: the code runner could not be used: {error}", "runnerUnusable")
            reply, reason = "", runner_unusable(error)
        return await self.result(reply, reason)

    def how(self) -> str:
        return stopped(self.stop_reason, self.context.max_steps)
