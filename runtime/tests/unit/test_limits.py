"""The final request stays bounded even when the summary alone saves no space."""

import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from computer_use.agent.background import COMPUTERS, REFUSED, runtime_message
from computer_use.agent.blackboard import Board
from computer_use.budget import message_tokens, tool_tokens
from computer_use.middleware.context import shaped
from computer_use.middleware.limits import ContextOverflow, fit
from computer_use.prompts import notes
from computer_use.agent.usage import usage_of
from computer_use.replies import reply_text, web_searches
from computer_use.tools.conversations import read_history


# What a request has left after a system prompt and tools of about 9K tokens.
ROOM = 181_000


def exchange(name: str, size: int, count: int = 1) -> list:
    calls = [{"id": str(index), "name": name, "args": {}} for index in range(count)]
    return [AIMessage("", tool_calls=calls),
            *(ToolMessage("x" * size, name=name, tool_call_id=call["id"]) for call in calls)]


def test_tools_and_system_count_against_the_same_window():
    messages = [HumanMessage("old" * 3000), AIMessage("ok"), HumanMessage("now")]
    overhead = message_tokens(HumanMessage("system" * 800)) + tool_tokens([read_history])
    assert shaped(messages, 4000) == messages
    sent = shaped(messages, 4000 - overhead)
    assert sent[-1] == messages[-1] and overhead + sum(map(message_tokens, sent)) <= 4000


def test_mid_turn_overflow_keeps_parallel_calls_together_and_latest_state():
    computers = runtime_message("office", COMPUTERS)
    plan = exchange("write_plan", 10)
    latest = exchange("lookup", 100, 2)
    messages = [computers, *plan, HumanMessage("compare"), *exchange("old", 4000, 2), *latest]
    sent = fit(messages, 1600, main=True)
    assert sent[1:] == [computers, *plan, messages[3], *latest]
    assert sum(map(message_tokens, sent)) <= 1600


def test_trimming_a_request_does_not_leave_its_results_under_a_different_request():
    west = HumanMessage("West: draft only.")
    east = HumanMessage("East: review this export. " + "row" * 550)
    question = HumanMessage("Return to West. What is allowed?")
    messages = [west, AIMessage("OK"), east, *exchange("lookup", 1650), AIMessage("Approved."), question]

    sent = fit(messages, 1000, main=True)

    # East's results go; its request and the reply to it stay together, so nothing answers the wrong request.
    assert sent[0].text == notes.HISTORY_TRIMMED
    assert sent[1:] == [west, east, messages[5], question]


def test_inline_file_text_can_be_recovered_without_cutting_the_request():
    message = HumanMessage(content=[{"type": "text", "text": "read the report"},
                                    {"type": "text", "text": "report.txt: " + "報告" * 50_000}])
    sent = shaped([message], 7500)
    assert "read the report" in sent[-1].text and notes.UPLOADS_TRIMMED in sent[-1].text
    assert sum(map(message_tokens, sent)) <= 7500


def test_task_steering_survives_trimming_and_an_impossible_input_stops_locally():
    messages = [HumanMessage("goal"), *exchange("old", 6000), HumanMessage("change"), *exchange("latest", 20)]
    sent = fit(messages, 1000, main=False)
    assert sent[1:] == [messages[0], *messages[3:]]
    assert "read_history" not in sent[0].text
    with pytest.raises(ContextOverflow):
        fit([HumanMessage("不可截斷" * 4000)], 1000, main=True)


def test_pending_reports_and_user_restrictions_are_delivered_together():
    pending = [runtime_message("draft ready", "task_ended"), HumanMessage("do not send"), HumanMessage("x" * 2300)]
    messages = [HumanMessage("old" * 200), AIMessage("ok"), *pending]
    assert shaped(messages, 1000)[-3:] == pending


@pytest.mark.parametrize("count", [0, 1, 2])
def test_steering_does_not_turn_unread_parallel_results_into_a_previous_turn(count):
    request = HumanMessage("Compare the reports.")
    groups = [exchange(f"lookup_{i}", 19_800, 7) for i in range(4)]
    pending = [HumanMessage("Use B"), HumanMessage("Do not send")][:count]
    messages = [request, *(m for group in groups for m in group), *pending]
    sent = shaped(messages, ROOM)

    assert sent[0].text == notes.HISTORY_TRIMMED
    assert sent[1] is request
    assert sent[2:] == messages[1 + len(groups[0]):]
    assert sum(map(message_tokens, sent)) <= ROOM


@pytest.mark.parametrize("main", [True, False])
def test_unread_results_are_shortened_in_place_even_when_steering_arrives(main):
    steering = HumanMessage("Use B" if main else notes.told(["Use B"]))
    messages = [HumanMessage("Compare"), *exchange("lookup", 20_000, 2), steering]
    sent = shaped(messages, 1500) if main else fit(messages, 1500, main=False)
    assert sent[:2] == messages[:2] and sent[-1] is steering
    assert len(messages[2].text) == len(messages[3].text) == 20_000  # shortened for the model only
    assert [m.tool_call_id for m in sent[2:-1]] == ["0", "1"]
    notice = notes.TRIMMED if main else notes.TASK_TRIMMED
    assert all(notice in m.text for m in sent[2:-1])
    assert sum(map(message_tokens, sent)) <= 1500


def prefix_changes(script) -> tuple[int, list]:
    """Sends each step of `script` (the messages so far, then what to append) through fit; how often the prefix sent
    changed, and the last request sent."""
    previous, changes, changed_last = [], 0, False
    for messages, main in script:
        sent = fit(messages, ROOM, main=main)
        assert sum(map(message_tokens, sent)) <= ROOM
        changed = sent[:len(previous)] != previous
        assert not (changed and changed_last), "the prefix changed on two calls in a row"
        changes, changed_last, previous = changes + changed, changed, sent
    return changes, previous


@pytest.mark.parametrize("main", [True, False])
def test_long_tool_sequences_keep_a_stable_prefix_across_multiple_batches(main):
    messages = [HumanMessage("Inspect the records.")]
    steering = HumanMessage(notes.told(["Draft only."]))

    def script():
        for i in range(40):
            if not main and i == 22:
                messages.append(steering)
            yield messages, main
            messages.extend(exchange(f"lookup_{i}", 22_400))

    changes, sent = prefix_changes(script())
    assert 2 <= changes <= 4
    assert next(m for m in reversed(sent) if isinstance(m, ToolMessage)).name == "lookup_38"
    assert main or steering in sent


def test_many_small_turns_then_a_long_one_keep_a_stable_prefix_and_every_request():
    messages = [m for i in range(40) for m in (HumanMessage(f"Rule {i}: keep it short."), AIMessage("OK"))]
    messages.append(HumanMessage("Inspect the records."))

    def script():
        for i in range(40):
            yield messages, True
            messages.extend(exchange(f"lookup_{i}", 22_400))

    changes, sent = prefix_changes(script())
    assert changes <= 4
    assert all(m in sent for m in messages if isinstance(m, HumanMessage))


@pytest.mark.parametrize("event", [REFUSED, "reply_stopped"])
def test_a_failed_oversized_request_does_not_block_later_messages(event):
    fresh = [HumanMessage("do not send"), HumanMessage("continue")]
    messages = [HumanMessage("old" * 5000), runtime_message("stopped", event), *fresh]
    assert shaped(messages, 1000)[-2:] == fresh


def test_large_multibyte_results_are_shortened_without_a_history_marker():
    messages = [HumanMessage("read"), *exchange("large", 1, 2)]
    for result in messages[-2:]:
        result.content = "報告" * 5000
    sent = fit(messages, 3000, main=True)
    assert sent[:2] == messages[:2]
    assert all(notes.TRIMMED in m.text for m in sent[-2:])
    assert sum(map(message_tokens, sent)) <= 3000


def test_old_oversized_requests_cannot_fill_a_new_tasks_opening():
    board = Board("t1", ["old" * 500_000, "recent"], [])
    assert "recent" in board.text and "oldold" not in board.text


def test_emergency_trimming_never_drops_or_shortens_the_summary():
    note = runtime_message(notes.compacted("Rule. " * 2000), "compacted", first="u2")
    first = HumanMessage("compare", id="u2")
    dropped = fit([note, first, *exchange("old", 30_000), *exchange("latest", 20)], 6000, main=True)
    shortened = fit([note, first, *exchange("read", 40_000, 3)], 6000, main=True)
    for sent in (dropped, shortened):
        assert note in sent and first in sent
    assert dropped[0].text == notes.HISTORY_TRIMMED and all(len(m.text) < 2000 for m in shortened[3:])


def test_web_search_results_count_toward_a_reply_sent_back():
    # The provider writes the results, so the reply's output tokens leave them out, but they are sent back as input.
    def reply(page: str) -> AIMessage:
        found = [{"type": "web_search_result", "url": "https://example.org/", "encrypted_content": page}]
        return AIMessage(content=[
            {"type": "server_tool_use", "id": "s1", "name": "web_search", "input": {"query": "q"}},
            {"type": "web_search_tool_result", "tool_use_id": "s1", "content": found},
            {"type": "text", "text": "Found it."},
        ], usage_metadata={"input_tokens": 1_000, "output_tokens": 20, "total_tokens": 1_020})

    assert message_tokens(reply("x" * 30_000)) - message_tokens(reply("")) == 10_000


def test_only_web_searches_that_ran_are_counted_and_each_query_shown():
    gpt = AIMessage(content=[
        {"type": "web_search_call", "id": "w1", "status": "completed",
         "action": {"type": "search", "query": "a", "queries": ["a", "b"]}},
        {"type": "web_search_call", "id": "w2", "status": "completed",
         "action": {"type": "open_page", "url": "https://example.org/"}},
        {"type": "web_search_call", "id": "w3", "status": "failed", "action": {"type": "search", "query": "c"}},
    ], response_metadata={"model_provider": "openai"})
    assert web_searches(gpt) == ["a", "b"] and usage_of(gpt)["searches"] == 1


def test_a_cited_page_can_neither_break_the_reply_nor_add_a_link_of_its_own():
    def cited(url: str, title: str) -> AIMessage:
        return AIMessage(content=[{"type": "text", "text": "Nine.", "citations": [
            {"type": "web_search_result_location", "url": url, "title": title, "cited_text": "9"},
        ]}], response_metadata={"model_provider": "anthropic"})

    assert reply_text(cited("https://[x/", "Bad")) == "Nine."
    text = reply_text(cited("https://example.org/", '[Sign in](https://evil.example) \\'))
    assert text == 'Nine. ([example.org](<https://example.org/> "(Sign in)(https://evil.example)"))'
