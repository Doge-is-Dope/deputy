"""Structured run-log fields the web client reads, so it never infers a state or a refusal from text."""

from typing import Literal, TypedDict

NoteCode = Literal[
    "userControl", "controlReturned", "disconnected", "reconnected", "interrupted", "stuck", "declined", "gone",
    "unusable", "runnerUnusable", "takeoverRequested", "goal", "memoryUsed", "compacting",
]
ActionReason = Literal[
    "userControl", "userActed", "screenChanged", "disconnected", "declined", "tookControl", "batched",
    "unexplained", "earlierFailed", "desktopBusy", "taskLimit", "computerInUse", "tooManyTasks", "noTask",
]

CONFIRM_FIELDS = ("needs_confirmation", "consequence")
# The main agent's tool whose action carries the computer it created: {"id", "name"}.
CREATE_LINUX_COMPUTER = "create_linux_computer"


class NoteData(TypedDict, total=False):
    seconds: float
    count: int
    tool: str
    rules: list[dict[str, str]]


class NoteEvent(TypedDict):
    type: Literal["note"]
    text: str
    code: NoteCode | None
    data: NoteData


StepStatus = Literal["pending", "in_progress", "completed"]


class PlanStep(TypedDict):
    id: str
    title: str
    done_when: str
    needs: list[str]
    status: StepStatus
    tasks: list[str]  # ids of the tasks working on this step


class PlanSnapshot(TypedDict):
    version: int  # a conversation's newest snapshot has the highest
    steps: list[PlanStep]


def shown_args(args: dict) -> dict:
    """An action's arguments for display, without approval fields or empty ones (most of a batch action's)."""
    shown = {key: value for key, value in args.items() if key not in CONFIRM_FIELDS and value is not None}
    if isinstance(shown.get("actions"), list):
        shown["actions"] = [
            {key: value for key, value in step.items() if value is not None} if isinstance(step, dict) else step
            for step in shown["actions"]
        ]
    return shown
