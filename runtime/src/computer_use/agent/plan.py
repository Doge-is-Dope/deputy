"""The plan the main agent last wrote for the user's message, and which steps are done. Each message starts without
one. Running tasks are passed in when it is shown, so a step and its task can be created in either order."""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass

from computer_use.events import PlanSnapshot, PlanStep
from computer_use.prompts import notes

MAX_STEPS = 12


@dataclass(frozen=True)
class Step:
    id: str
    title: str
    done_when: str = ""
    needs: tuple[str, ...] = ()  # steps it comes after, for readers only; nothing blocks on them


class PlanError(ValueError):
    """A plan that can't be written, with a message for the main agent."""


class Plan:
    def __init__(self):
        self.steps: tuple[Step, ...] = ()
        self.done: set[str] = set()
        self.version = 0  # of the latest snapshot; the newest in a session's logs has the highest

    def write(self, steps: Sequence[Step], finished: Iterable[str] = (), reopened: Iterable[str] = ()) -> None:
        """Replace the list. Kept steps keep their done state unless named in `finished` or `reopened`."""
        ids = {step.id for step in steps}
        if not 1 <= len(steps) <= MAX_STEPS or len(ids) != len(steps) or not all(s.id and s.title for s in steps):
            raise PlanError(notes.bad_plan(MAX_STEPS))
        self.steps = tuple(steps)
        self.done = ((self.done | set(finished)) - set(reopened)) & ids

    def finish(self, ids: Sequence[str]) -> list[str]:
        """Mark steps done. Returns the ids the plan doesn't have."""
        known = {step.id for step in self.steps}
        self.done |= set(ids) & known
        return [id for id in ids if id not in known]

    def snapshot(self, running: Mapping[str, Sequence[str]]) -> PlanSnapshot:
        """The plan with a new version, each step with its running tasks (`running`: task ids by step id)."""
        self.version += 1
        return {"version": self.version, "steps": self.view(running)}

    def view(self, running: Mapping[str, Sequence[str]]) -> list[PlanStep]:
        return [self._shown(step, running.get(step.id, ())) for step in self.steps]

    def _shown(self, step: Step, tasks: Sequence[str]) -> PlanStep:
        """In progress once a task is on it and the steps it needs are done, so a task given several steps shows on
        the first open one. A needed step the plan no longer has blocks nothing."""
        known = {each.id for each in self.steps}
        ready = all(need in self.done for need in step.needs if need in known)
        status = "completed" if step.id in self.done else "in_progress" if tasks and ready else "pending"
        return {"id": step.id, "title": step.title, "done_when": step.done_when, "needs": list(step.needs),
                "status": status, "tasks": list(tasks)}
