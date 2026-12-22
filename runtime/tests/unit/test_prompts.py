"""The runtime's words are put together only by the functions in prompts/, from typed values: each, given sample values,
gives text with no slot left unfilled. A function added there later must be rendered here too."""

import importlib
import inspect
import pkgutil
import re
from typing import get_args

import pytest

from computer_use import prompts
from computer_use.middleware.desktop import Stop
from computer_use.memory import Memory, Source
from computer_use.prompts import coding, computer, main, memory, notes, review, skills

STEPS = ["clicked Start", "typed hello"]
EARLIER = [{"agent": "computer", "task": "open Notepad", "stop_reason": "replied", "reply": "", "actions": STEPS}]
RULES = [
    Memory("m1", "local", project, "Save to Documents", "they said so", "saving files", Source("t1", "r1", "said"), 0, 0)
    for project in (None, "p1")
]

RENDERS = [
    *[(main.main_prompt, (search,)) for search in (False, True)],
    (main.start_task, (6, [("computer", computer.ABOUT), ("coding", coding.ABOUT)])),
    *[(computer.stopped, (reason, 40, 3)) for reason in ("replied", "step_limit", "error", *get_args(Stop))],
    (computer.typed_on, (4,)),
    (computer.user_had_control, (12.6,)),
    (computer.disconnected_for, ("Office PC", 3.2)),
    (computer.declined, (None,)),
    (computer.declined, ("not now",)),
    *[(coding.stopped, (reason, 40)) for reason in ("replied", "step_limit", "error")],
    (coding.runner_unusable, (RuntimeError("no runner"),)),
    (coding.working_folder, ("/workspace/conversation",)),
    (review.review_context, ("Goal: open Notepad", ["stop after"], STEPS)),
    (review.review_request, ("Goal: open Notepad", "press Delete")),
    (notes.started, ("t1",)),
    (notes.full, (6,)),
    (computer.computer_in_use, ("t1", 200.0)),
    (computer.held_for, (42.4,)),
    (computer.no_such_computer, ("nowhere",)),
    (computer.system_prompt, (True, "linux")),
    (computer.desktop_busy, (None,)),
    (computer.desktop_busy, (75.0,)),
    (notes.message_rounds, (3,)),
    (computer.desktop_offline, ("no RDP session",)),
    (computer.several_computers, ([("Office PC", "office"), ("Lab", "lab")],)),
    (computer.computers_named, ([("Office PC", "office"), ("Lab", "lab")],)),
    (computer.listed_computers, ([("Office PC", "office", "windows"), ("Lab", "lab", "linux")],)),
    (computer.listed_computers, ([],)),
    *[(computer.no_computer, (can_create,)) for can_create in (True, False)],
    (computer.computer_created, ("Curious Otter", "a1b2c3d4e5f6")),
    (computer.not_created, ("each user has at most 2 local computers",)),
    (main.create_linux_computer, (2,)),
    (notes.no_task, ("t9",)),
    (notes.history_next, (3, 120)),
    (notes.history_next, (4, 0, True)),
    (notes.no_conversation, ("0a1b",)),
    (notes.conversation, ("User: write the notes", 0)),
    (notes.conversation, ("You: Done.", 23)),
    (notes.since_heard, (["and save it"],)),
    (notes.task_ended, ("t1", "computer", "open Notepad")),
    (notes.task_failed, ("t1", "computer", "open Notepad", "APIError: overloaded")),
    (notes.missed, (["and save it", "as a.txt"],)),
    (notes.task_running, ("t1", "computer", 75, "open Notepad", STEPS)),
    (notes.task_stopped, ("t1", "computer", "open Notepad")),
    (notes.stopped_by_user, ("t2", "coding", "add 2 and 2")),
    (notes.bad_plan, (12,)),
    (notes.plan_left, (["2"],)),
    (notes.steps_finished, (["9"],)),
    (notes.task_asks, ("t1", "computer", "Which file?")),
    (notes.plan_on_board, ([{"id": "1", "title": "Find it", "done_when": "Found", "needs": ["0"], "status": "in_progress",
                             "tasks": ["t1", "t2"]}], "t1")),
    (notes.others_at_work, ([{"id": "t2", "agent": "coding", "title": "Add", "steps": ["2"]}], "t1")),
    (notes.blackboard, (["open Notepad"], EARLIER)),
    (notes.opening, ("open Notepad", ["open notepad please"], "Earlier in this conversation")),
    (notes.opening, ("open Notepad", ["open notepad please"], "", "Rules the user taught")),
    (notes.told, (["and save it"],)),
    *[(notes.not_shown, ("年報.pdf", pages)) for pages in (120, None)],
    *[(notes.shown_above, ("年報.pdf", pages)) for pages in (120, None)],
    (notes.no_attachment, ("年報.pdf",)),
    (notes.code_only, ("data.xlsx",)),
    (notes.attachment_pages, ("年報.pdf", 1, 14, 120)),
    (notes.past_end, ("report.pdf", 40)),
    (notes.no_pages, (5, 3)),
    (notes.compacted, ("The user wants drafts only.",)),
    (notes.current_plan, ([{"id": "1", "title": "Find it", "done_when": "Found", "needs": [], "status": "in_progress",
                            "tasks": []}],)),
    (notes.computers_now, ("- pc1: the office PC",)),
    (notes.plan_lines, ([{"id": "1", "title": "Find it", "done_when": "", "needs": ["2"], "status": "pending",
                          "tasks": ["t1"]}],)),
    *[(notes.attached_for_code, ("data.xlsx", "2 KB", text)) for text in (None, "a,b")],
    (notes.placed_at, ("報表 (2).xlsx", "%LOCALAPPDATA%\\WindowsTools\\files\\t1\\報表 (2).xlsx")),
    (notes.not_placed, ("notes.txt", notes.NO_FILE_HOST)),
    *[(notes.files_for_task, (placed, missed)) for placed, missed in (
        (["- a.xlsx: attachments/a.xlsx"], []), ([], ["- b.txt: not available (why)"]))],
    (notes.too_big, ("報表.xlsx", 32 * 2**20)),
    (notes.send_folder, ("~/Shared/t1",)),
    (notes.not_a_name, ("../x",)),
    (notes.no_such_file, ("報表.xlsx",)),
    (notes.no_lease, ("The Windows Tools host did not answer.",)),
    *[(notes.files_later, ("Windows Tools is unavailable right now", names)) for names in ([], ["報表.xlsx"])],
    (notes.not_a_file, ("報表.xlsx",)),
    (notes.not_a_conversation, ("../t1",)),
    (notes.not_sent, ("there is no a.txt in the folder",)),
    (notes.clause, ("There is no a.txt in the folder.",)),
    (notes.not_kept, (ValueError("refused"),)),
    (notes.sent, ("報表.xlsx",)),
    (notes.no_send, (notes.OLDER_TAKE_HOST,)),
    (notes.sent_files, (["- [報表.xlsx](sandbox:/workspace/t1/computer/0a1b2c3d/%E5%A0%B1%E8%A1%A8.xlsx)"],)),
    (notes.sent_link, ("a [b].txt", "sandbox:/workspace/t1/computer/0a1b2c3d/a%20%5Bb%5D.txt")),
    (notes.today, ("Asia/Taipei",)),
    (notes.today, (None,)),
    *[(notes.following, (count,)) for count in (1, 2)],
    *[(notes.stopped, (reason, 40)) for reason in ("replied", "step_limit")],
    (notes.report, ("computer-use agent", "it replied", "Done.", STEPS, "The screen now.")),
    *[(memory.line, (rule,)) for rule in RULES],
    (memory.recalled, (RULES,)),
    (memory.handed, (RULES,)),
    (skills.section, ([("windows", "Starting apps on Windows.")],)),
    *[(computer.system_prompt, (browser,)) for browser in (True, False)],
]


@pytest.mark.parametrize(
    ("build", "values"), RENDERS, ids=[f"{build.__module__.rsplit('.', 1)[1]}.{build.__name__}" for build, _ in RENDERS]
)
def test_each_function_fills_every_slot(build, values):
    text = build(*values)
    assert isinstance(text, str) and text
    assert not re.search(r"\{\w+(?:[:!][^}]*)?\}", text)


def test_every_function_in_prompts_is_rendered():
    names = [each.name for each in pkgutil.iter_modules(prompts.__path__)]
    modules = [importlib.import_module(f"{prompts.__name__}.{name}") for name in names]
    functions = {
        function for module in modules for function in vars(module).values()
        if inspect.isfunction(function) and function.__module__ == module.__name__
    }
    assert functions == {build for build, _ in RENDERS}
