"""What the main agent's model is sent of a long conversation (middleware.context), and its tool to read attachments
back (tools.attachments)."""

import base64
import io
import uuid
from unittest.mock import AsyncMock

import pypdfium2
import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from computer_use.agent.background import COMPACTED, REFUSED, runtime_message
from computer_use.agent.history import take_up
from computer_use.agent.models import build_chat_model
from computer_use.agent.trajectory import Trajectory
from computer_use.budget import COMPACT_AT, INPUT_LIMIT, PAGE_TOKENS, READ_PAGES, message_tokens
from computer_use.config import Choice
from computer_use.files.media import PDF
from computer_use.middleware.limits import ContextOverflow
from computer_use.middleware.context import compaction, due, loaded, shaped, transcript
from computer_use.prompts import notes
from computer_use.storage import MAIN
from computer_use.tools.attachments import READ_ATTACHMENT, attachment_tool
from computer_use.tools.conversations import HISTORY_CHARS, READ_HISTORY, read_history
from conftest import OTHER, file_runs, fixture_png

SCREEN = {"type": "image", "base64": "iVBORw0KGgo=", "mime_type": "image/png"}


def pdf(name: str, pages: int, file: str | None = None) -> dict:
    return {"type": "file", "file": file or f"{name}.pdf", "mime_type": PDF, "filename": name, "pages": pages}


def user(text: str, *attached: dict) -> HumanMessage:
    blocks = [part for block in attached for part in ({"type": "text", "text": f"{block['filename']}:"}, block)]
    return HumanMessage(content=[{"type": "text", "text": text}, *blocks] if attached else text, id=str(uuid.uuid4()))


def summary(first: HumanMessage, text: str = "Summary.") -> HumanMessage:
    """The note CompactionMiddleware logs once a summary of everything before `first` is written."""
    return runtime_message(notes.compacted(text), COMPACTED, first=first.id)


def due_now(messages: list) -> int | None:
    return due(messages, compaction(messages)[1])


def reply(text: str, read: int, *calls: dict) -> AIMessage:
    return AIMessage(content=text, tool_calls=list(calls), id=str(uuid.uuid4()),
                     usage_metadata={"input_tokens": read, "output_tokens": 10, "total_tokens": read + 10})


def call(call_id: str, tool: str, **args) -> dict:
    return {"id": call_id, "name": tool, "args": args, "type": "tool_call"}


def texts(message) -> str:
    return message.content if isinstance(message.content, str) else " ".join(
        block["text"] for block in message.content if block.get("type") == "text")


def files(message) -> list[str]:
    return [block["file"] for block in message.content if isinstance(block, dict) and "file" in block] \
        if isinstance(message.content, list) else []


def test_a_message_shows_each_attachment_that_still_fits_in_full_and_names_the_rest():
    big = [pdf(f"part{n}.pdf", 10) for n in range(3)]  # 35K each: only the first fits the upload budget
    photo = {"type": "image", "file": "photo.png", "mime_type": "image/png", "filename": "photo.png"}
    sent = shaped([user("compare these", *big, photo)])[0]

    assert files(sent) == ["part0.pdf.pdf", "photo.png"]  # a small one after a large one still goes
    assert notes.not_shown("part1.pdf", 10) in texts(sent)
    assert notes.not_shown("part2.pdf", 10) in texts(sent)


def test_under_the_limit_nothing_is_compacted():
    messages = [user("read this", pdf("a.pdf", 10)), reply("It says yes.", 40_000), user("and then?")]
    assert due_now(messages) is None and shaped(messages) == messages


def test_past_the_limit_a_users_message_compacts_everything_before_it():
    messages = [user("Draft only.", pdf("a.pdf", 13)), reply("Read.", 60_000), user("and this"),
                reply("Done.", COMPACT_AT + 1), user("now?")]
    assert due_now(messages) == 4
    messages.append(summary(messages[4]))
    sent = shaped(messages)
    assert sent == [messages[5], messages[4]] and due_now(messages) is None


def test_a_compaction_is_not_repeated_until_a_new_measurement_passes_the_limit():
    messages = [user("one"), reply("Done.", COMPACT_AT + 1), user("two")]
    messages.append(summary(messages[2]))
    assert due_now([*messages, user("three")]) is None  # the old measure no longer counts
    assert due_now([*messages, reply("OK.", 30_000), user("three")]) is None
    assert due_now([*messages, reply("OK.", COMPACT_AT + 1), user("three")]) == 5


def test_unread_results_stay_verbatim_with_the_call_that_asked_for_them():
    start = call("c1", "start_task", agent="computer", task="x", title="x")
    messages = [user("go"), reply("", COMPACT_AT + 1, start), ToolMessage("Started.", tool_call_id="c1", name="start_task"),
                user("also this")]
    assert due_now(messages) == 1  # the summary stops before the call whose result the model has yet to read
    messages.append(summary(messages[1]))
    assert shaped(messages) == [messages[4], *messages[1:4]]
    messages.append(reply("OK.", 20_000))
    assert due_now([*messages, user("next")]) is None


def test_unread_reports_stay_verbatim_after_the_summary():
    report = runtime_message("Task t1 ended.", "task_ended").model_copy(update={"id": "r1"})
    messages = [user("go"), reply("Started.", COMPACT_AT + 1), report, user("and?")]
    assert due_now(messages) == 2
    messages.append(summary(messages[2]))
    assert shaped(messages) == [messages[4], report, messages[3]]


def test_the_transcript_names_media_and_leaves_out_reasoning():
    thought = AIMessage(content=[{"type": "thinking", "thinking": "private-thought"}, {"type": "text", "text": "Read it."}],
                        tool_calls=[call("q", "ask_user", question="Which quarter?")],
                        usage_metadata={"input_tokens": COMPACT_AT + 1, "output_tokens": 1, "total_tokens": 1})
    report = runtime_message("Task t1 ended.", "task_ended", [SCREEN])
    messages = [user("Draft only.", pdf("a.pdf", 13)), thought, ToolMessage("Asked.", tool_call_id="q", name="ask_user"),
                report, user("Q3")]
    text = transcript(messages, 4)
    assert "Draft only." in text and notes.not_shown("a.pdf", 13) in text and "Which quarter?" in text
    assert "private-thought" not in text and "iVBORw0KGgo" not in text and "Q3" not in text


def test_a_second_compaction_reads_the_first_summary_and_only_the_newest_is_sent():
    messages = [user("one"), reply("Done.", COMPACT_AT + 1), user("two")]
    messages.append(summary(messages[2], "First summary."))
    messages += [reply("OK.", COMPACT_AT + 1), user("three")]
    point = due_now(messages)
    assert point == 5 and "First summary." in transcript(messages, point) and "one" not in transcript(messages, point)
    messages.append(summary(messages[5], "Second summary."))
    sent = shaped(messages)
    assert sent[0] is messages[6] and sent[1:] == [messages[5]]
    assert not any("First summary." in m.text for m in sent)


def test_between_compactions_the_prefix_sent_does_not_change():
    messages = [user("one"), reply("Done.", COMPACT_AT + 1), user("two")]
    messages.append(summary(messages[2]))
    previous = shaped(messages)
    for n in range(6):
        messages += [reply(f"Answer {n}.", 20_000 + n * 10_000), user(f"question {n}")]
        sent = shaped(messages)
        assert sent[:len(previous)] == previous
        previous = sent


def test_without_a_summary_the_whole_history_goes_within_the_limit():
    messages = [user("one", pdf("a.pdf", 13)), reply("Done.", COMPACT_AT + 1), user("two")]
    assert due_now(messages) == 2 and shaped(messages) == messages  # due, but the summary failed
    earlier = summary(messages[0])
    with_note = [messages[0], earlier, *messages[1:]]
    assert shaped(with_note) == [earlier, *messages]


def test_a_refused_request_is_summarized_not_sent_again_even_while_a_task_ran():
    # Refused for size or for a file the provider could not read: the next message starts from a summary.
    stopped = runtime_message(notes.task_stopped("t1", "computer", "x"), "task_stopped").model_copy(update={"id": "s1"})
    bad = {"type": "image", "file": "bad.png", "mime_type": "image/png", "filename": "bad.png"}
    messages = [user("one"), reply("Read.", 20_000), user("look", bad), runtime_message(notes.REQUEST_REFUSED, REFUSED),
                stopped, user("again?")]
    assert due_now(messages) == 4
    messages.append(summary(messages[4]))
    assert shaped(messages) == [messages[6], stopped, messages[5]]


async def test_read_history_skips_summaries_and_keeps_its_numbering():
    messages = [user("Rule: draft only."), reply("OK.", COMPACT_AT + 1), user("next")]
    messages.append(summary(messages[2], "SUMMARY-TEXT"))
    found = await read_history.ainvoke({"state": {"messages": messages}, "query": "draft"})
    assert "[1 user] Rule: draft only." in found
    assert "SUMMARY-TEXT" not in await read_history.ainvoke({"state": {"messages": messages}, "start": 1})


async def test_a_summary_and_what_follows_go_to_both_providers(settings):
    settings.openai_api_key = settings.anthropic_api_key = "sk-offline"
    messages = [user("one"), reply("Done.", COMPACT_AT + 1), user("two", pdf("a.pdf", 2))]
    messages.append(summary(messages[2]))
    sent = await loaded(Files(), "t", shaped(messages))
    openai = build_chat_model(Choice("openai:gpt-6-luna", "high"), settings)._get_request_payload(sent)
    anthropic = build_chat_model(Choice("anthropic:claude-sonnet-5-5", "high"), settings)._get_request_payload(sent)
    assert [item["role"] for item in openai["input"]] == ["user", "user"]
    assert [m["role"] for m in anthropic["messages"]] == ["user"]  # consecutive user messages merge
    assert "Summary." in str(openai) and "Summary." in str(anthropic)


class Files:
    async def get_media(self, thread, name):
        return b"%PDF-1.7"


def read(name: str, text: str, *blocks: dict, id: str = "r") -> list:
    return [reply("", 10_000, call(id, READ_ATTACHMENT, name=name)),
            ToolMessage(content=[{"type": "text", "text": text}, *blocks] if blocks else text, tool_call_id=id,
                        name=READ_ATTACHMENT)]


def test_only_the_latest_reads_that_fit_together_show():
    reads = [part for n in range(4)
             for part in read("a.pdf", f"a.pdf, part {n}:", pdf("a.pdf", 14, f"p{n}.pdf"), id=f"r{n}")]
    sent = shaped([user("read it all"), *reads])
    assert [files(message) for message in sent if isinstance(message, ToolMessage)] == [[], [], ["p2.pdf"], ["p3.pdf"]]
    assert notes.not_shown("a.pdf", 14) in texts(sent[2])


def test_pages_read_twice_show_where_they_were_first_read_and_a_refused_read_stays_as_it_was():
    first = read("a.pdf", "a.pdf, pages 1-14 of 40:", pdf("a.pdf", 14, "p1.pdf"), id="r1")
    refused = read("b.pdf", "Not executed: no such file.", id="r2")
    other = read("a.pdf", "a.pdf, pages 15-28 of 40:", pdf("a.pdf", 14, "p2.pdf"), id="r3")
    again = read("a.pdf", "a.pdf, pages 1-14 of 40:", pdf("a.pdf", 14, "p1.pdf"), id="r4")

    sent = shaped([user("look"), *first, *refused, *other, *again])

    assert files(sent[2]) == ["p1.pdf"]
    assert sent[4].content == "Not executed: no such file."
    assert files(sent[6]) == ["p2.pdf"]  # other pages of the same file stay
    assert files(sent[8]) == [] and notes.shown_above("a.pdf", 14) in texts(sent[8])


def test_reading_an_upload_again_counts_it_once_and_shows_it_where_it_was_attached():
    original = pdf("report.pdf", 13, "old.pdf")
    revised = pdf("report.pdf", 13, "new.pdf")
    photo = {"type": "image", "file": "map.png", "filename": "map.png", "mime_type": "image/png"}
    messages = [user("Original", original), reply("OK", 30_000), user("Compare", revised, photo),
                *read("report.pdf", "Revised", revised, id="r1"), *read("map.png", "Map", photo, id="r2")]
    sent = shaped(messages)
    assert [files(m) for m in sent] == [["old.pdf"], [], ["new.pdf", "map.png"], [], [], [], []]
    assert notes.shown_above("report.pdf", 13) in texts(sent[4]) and notes.shown_above("map.png") in texts(sent[6])


def test_reading_what_shows_already_leaves_the_messages_before_it_as_sent():
    messages = [user("See this", pdf("report.pdf", 13, "r.pdf")), reply("Seen.", 30_000), user("Page 3 again?")]
    before = shaped(messages)
    messages += [reply("", 40_000, call("r1", READ_ATTACHMENT, name="report.pdf")),
                 *read("report.pdf", "report.pdf:", pdf("report.pdf", 13, "r.pdf"), id="r1")[1:]]
    after = shaped(messages)
    assert after[:len(before)] == before  # the prompt prefix the provider cached still matches
    assert files(after[-1]) == [] and notes.shown_above("report.pdf", 13) in texts(after[-1])


def test_a_read_brings_back_what_no_longer_showed_where_it_was_attached():
    old = pdf("old.pdf", 14, "o.pdf")
    newer = [pdf(f"new{n}.pdf", 14) for n in range(3)]  # with the upload budget, these leave no room for old.pdf
    messages = [user("Keep", old), reply("OK", 20_000), *(user(f"and {n}", each) for n, each in enumerate(newer))]
    before = shaped(messages)
    assert files(before[0]) == []
    messages += [reply("", 90_000, call("r1", READ_ATTACHMENT, name="old.pdf")),
                 *read("old.pdf", "old.pdf:", old, id="r1")[1:]]
    after = shaped(messages)
    assert after[0] == before[0] and files(after[-1]) == ["o.pdf"]
    # Read again, it stays where it was brought back.
    messages += [reply("", 90_000, call("r2", READ_ATTACHMENT, name="old.pdf")),
                 *read("old.pdf", "old.pdf:", old, id="r2")[1:]]
    again = shaped(messages)
    assert again[:len(after)] == after and notes.shown_above("old.pdf", 14) in texts(again[-1])


def test_one_file_twice_in_a_message_shows_first_and_is_named_after():
    sent = shaped([user("twice", pdf("a.pdf", 5), pdf("a.pdf", 5))])
    assert sent[0].content[2]["type"] == "file" and sent[0].content[4]["text"] == notes.shown_above("a.pdf", 5)


def test_a_trimmed_request_shows_a_file_read_again_where_it_was_last_read():
    def search(id: str) -> list:
        return [reply("", 1_000, call(id, "search", q="x")),
                ToolMessage(content="w " * 60_000, tool_call_id=id, name="search")]
    report = pdf("a.pdf", 13, "a.pdf")
    messages = [user("go"), *read("a.pdf", "a.pdf:", report, id="r1"),
                *(m for n in range(5) for m in search(f"s{n}")),  # past INPUT_LIMIT: the oldest exchanges go
                *read("a.pdf", "a.pdf:", report, id="r2"), *read("a.pdf", "a.pdf:", report, id="r3")]
    sent = shaped(messages)
    assert notes.HISTORY_TRIMMED in texts(sent[0])
    assert [f for m in sent for f in files(m)] == ["a.pdf"] and files(sent[-1]) == ["a.pdf"]


@pytest.fixture
def pages():
    """A PDF of 40 pages."""
    document = pypdfium2.PdfDocument.new()
    for _ in range(40):
        document.new_page(612, 792)
    out = io.BytesIO()
    document.save(out)
    document.close()
    return out.getvalue()


async def attached_in(tmp_path, *messages: HumanMessage):
    """A conversation's store, its id, and the messages as logged, which name their files."""
    store = file_runs(tmp_path).of("local")
    log = Trajectory(store, await store.create())
    log.start("read", None, "openai:gpt-6-luna", "openai:gpt-6-luna")
    logged = [await log.input(message, MAIN) for message in messages]
    return store, log.run, logged


def reading(store, thread, messages):
    async def result(call_id="c1", **args):
        return await attachment_tool(store, thread).ainvoke(call(call_id, READ_ATTACHMENT, state={"messages": messages}, **args))
    return result


def upload(name: str, data: bytes, mime_type: str, **more) -> dict:
    return {"type": "image" if mime_type.startswith("image/") else "file", "base64": base64.b64encode(data).decode(),
            "mime_type": mime_type, "filename": name, **more}


async def test_reading_an_attachment_shows_a_range_of_pages_kept_once_and_the_latest_of_a_name(tmp_path, pages):
    store, thread, messages = await attached_in(
        tmp_path,
        user("old", upload("r.pdf", b"%PDF-old", PDF, pages=1)),
        user("new", upload("r.pdf", pages, PDF, pages=40), upload("photo.png", b"png", "image/png"),
             upload("data.xlsx", b"xlsx", "application/octet-stream")),
    )
    result = reading(store, thread, messages)

    first = await result(name="r.pdf")
    (said, block) = first.content
    assert said["text"] == notes.attachment_pages("r.pdf", 1, READ_PAGES, 40) and block["pages"] == READ_PAGES
    assert len(pypdfium2.PdfDocument(await store.get_media(thread, block["file"]))) == READ_PAGES
    again = await result(name="r.pdf", first_page=39)
    assert again.content[0]["text"] == notes.attachment_pages("r.pdf", 39, 40, 40)
    store.get_media = AsyncMock(wraps=store.get_media)
    assert (await result(name="r.pdf", first_page=1)).content[1] == block
    store.get_media.assert_not_awaited()  # the range is already stored
    old = await result(name="r.pdf", message=1)
    assert old.content[1]["pages"] == 1
    missing = await result(name="photo.png", message=1)
    assert missing.status == "error" and "message 1" in missing.content
    photo = await result(name="photo.png")
    assert photo.content[1] == {"type": "image", "file": photo.content[1]["file"], "mime_type": "image/png",
                                "filename": "photo.png"}
    for args, why in (({"name": "nope.pdf"}, notes.no_attachment("nope.pdf")), ({"name": "data.xlsx"}, notes.code_only("data.xlsx")),
                      ({"name": "r.pdf", "first_page": 41}, notes.past_end("r.pdf", 40)),
                      ({"name": "r.pdf", "first_page": 5, "last_page": 3}, notes.no_pages(5, 3))):
        refused = await result(**args)
        assert refused.status == "error" and why in refused.content
    assert PAGE_TOKENS * READ_PAGES <= COMPACT_AT // 2 and COMPACT_AT // PAGE_TOKENS + READ_PAGES < 100


async def test_a_read_sends_the_pages_it_names(tmp_path, pages):
    store, thread, messages = await attached_in(tmp_path, user("see", upload("r.pdf", pages, PDF, pages=40)))
    result = await reading(store, thread, messages)(name="r.pdf", last_page=2)
    (sent,) = await loaded(store, thread, [result])
    assert "file" not in sent.content[1] and "pages" not in sent.content[1]
    assert len(pypdfium2.PdfDocument(base64.b64decode(sent.content[1]["base64"]))) == 2


def test_a_single_turn_shares_one_media_budget_across_uploads_and_reads():
    messages = [user("compare", pdf("intro.pdf", 14), pdf("report.pdf", 60)),
                *read("report.pdf", "first", pdf("report.pdf", 14, "first.pdf"), id="r1"),
                *read("report.pdf", "second", pdf("report.pdf", 14, "second.pdf"), id="r2")]
    assert [f for m in shaped(messages) for f in files(m)] == ["first.pdf", "second.pdf"]
    assert files(messages[0]) == ["intro.pdf.pdf", "report.pdf.pdf"]


def test_many_screens_in_one_report_count_individually():
    last = dict(SCREEN, base64="ZmluYWw=")
    report = runtime_message("done", "task_ended", [SCREEN] * 20 + [last])
    sent, = shaped([report])
    assert sent.content.count(SCREEN) == 19 and sent.content[-1] == last
    assert report.content.count(SCREEN) == 20
    small, = shaped([report], 3_000)
    assert SCREEN not in small.content and small.content[-1] == last


async def test_history_pages_are_bounded_searchable_and_do_not_include_private_blocks():
    messages = [
        user("早" * HISTORY_CHARS + "記錄", pdf("data.pdf", 2, "hidden-file")),
        AIMessage(content=[{"type": "thinking", "thinking": "hidden-thought"}],
                  tool_calls=[call("a", "ask_user", question="Which quarter?")]),
        ToolMessage("hidden-copy", name=READ_HISTORY, tool_call_id="h1"),
        runtime_message("The result was Q4.", "task_ended"),
    ]

    async def page(**options):
        return await read_history.ainvoke({"state": {"messages": messages}, **options})

    first = await page()
    assert "記錄" not in first and len(first) <= HISTORY_CHARS + 200
    second = await page(start=1, offset=first.count("早"))
    assert first.count("早") + second.count("早") == HISTORY_CHARS
    assert "記錄" in second and "Which quarter?" in second and "Q4" in second and "hidden" not in second
    assert "記錄" in await page(query="記錄")
    assert await page(query="hidden") == notes.NO_HISTORY
    assert await page(start=5) == notes.NO_HISTORY


@pytest.mark.parametrize(("query", "body", "offset", "hit"), [
    ("ABA", "aBaBa", 0, 0),
    ("ABA", "aBaBa", 111, 2),
    ("哈哈", "哈哈哈", 0, 0),
    ("[a.b]", "[A.B] [axb] [a.B]", 0, 12),
    ("isk", "İ中文ıſK", 0, 3),
    ("工單A", "工單a 工單A", 0, 4),
])
async def test_history_search_keeps_last_non_overlapping_literal_and_original_offsets(query, body, offset, hit):
    text = "x" * 110 + body + "y" * 110
    result = await read_history.ainvoke({"state": {"messages": [user(text)]}, "query": query, "offset": offset})
    start = 110 + hit
    left = max(offset, start - 96)
    excerpt = (" … " if left > offset else "") + text[left:start + len(query) + 96] + " …"
    assert result == notes.HISTORY_HEADER + "[1 user] " + excerpt


@pytest.mark.parametrize(("site", "shift"), [("Site", "Shift"), ("站點", "班次")])
async def test_history_search_term_order_preserves_hits_and_excerpts(site, shift):
    text = site + "x" * 300 + "WX-724" + "y" * 300 + shift
    state = {"messages": [user(text), user(site + shift), user("WX-724")]}
    terms = [site.lower(), shift.upper(), "wx-724"]
    result = await read_history.ainvoke({"state": state, "query": terms})
    assert result == await read_history.ainvoke({"state": state, "query": terms[::-1]})
    parts = [site + "x" * 96, "x" * 96 + "WX-724" + "y" * 96, "y" * 96 + shift]
    assert result == notes.HISTORY_HEADER + "[1 user] " + " … ".join(parts)


async def test_history_search_is_scoped_newest_first_and_pages_backward():
    messages = [user("South retest Monday"), AIMessage("South retest underway."),
                user("North retest Wednesday"), user("SOUTH retest Friday"),
                runtime_message("South retest status", "task_ended"),
                ToolMessage("South retest result", name="lookup", tool_call_id="l")]

    async def page(**opts):
        return await read_history.ainvoke({"state": {"messages": messages}, **opts})

    hits = await page(query=["south", "RETEST"], role="user")
    assert hits.index("[4 user]") < hits.index("[1 user]")
    assert "North" not in hits and "underway" not in hits and "result" not in hits
    assert "result" in await page(query="South", role="tool")
    assert "status" in await page(query="South", role="runtime")
    assert await page(query="South", start=2, end=3, role="user") == notes.NO_HISTORY
    assert (await page(start=3, end=3)).splitlines()[-1] == "[3 user] North retest Wednesday"
    messages[:] = [user("South " + "x" * 350) for _ in range(40)]
    first = await page(query="South")
    assert "[40 user]" in first and "[1 user]" not in first
    oldest = min(int(line[1:].split()[0]) for line in first.splitlines() if " user]" in line)
    assert f"end={oldest - 1}" in first
    second = await page(query="South", end=oldest - 1)
    assert f"[{oldest - 1} user]" in second and f"[{oldest} user]" not in second


async def test_oversized_pasted_rows_keep_instructions_and_can_be_recovered():
    rows = "".join(f"2025-01-01T10:23:00Z,ID-{i:06},A01,REF-12345678,PASS,ms=54\n" for i in range(4500))
    rows = rows.replace("ID-002234,", "ID-002234,extra,")
    message = user("Look up ID-002234.\ntime,id,hub,ref,status,time\n" + rows + "Draft only.")
    original = message.text
    # Too large for what is left: refused here, not cut. The page sends such a paste as a file.
    with pytest.raises(ContextOverflow, match="attached file"):
        shaped([message], 50_000)
    # Once a summary replaces it, it is no longer sent, and read_history finds any row.
    messages = [message, reply("Checked.", COMPACT_AT + 1), user("and now?")]
    messages.append(summary(messages[2]))
    assert not any("ID-001000" in m.text for m in shaped(messages))
    assert message.text == original
    hit = await read_history.ainvoke({"state": {"messages": [message]}, "query": "ID-002234"})
    assert "ID-002234,extra,A01,REF-12345678" in hit


async def test_old_photos_can_displace_recent_uploads_without_loading_the_other_batches(tmp_path):
    batches = []
    for start in range(0, 60, 5):
        photos = [upload(f"{i}.png", fixture_png(str(i)), "image/png") for i in range(start, start + 5)]
        batches.append(user("Keep these.", *photos))
    store, thread, logged = await attached_in(tmp_path, *batches)
    messages = [m for batch in logged for m in (batch, reply("OK", 4_000))]
    messages.append(user("Compare 2.png and 27.png."))
    store.get_media = AsyncMock(wraps=store.get_media)
    lookup = reading(store, thread, messages)
    for number in (2, 27):
        name = f"{number}.png"
        result = await lookup(call_id=f"read-{number}", name=name)
        messages.extend([reply("", 4_000, call(result.tool_call_id, READ_ATTACHMENT, name=name)), result])
    sent = await loaded(store, thread, shaped(messages))
    photos = [b for m in sent if isinstance(m.content, list) for b in m.content if b["type"] == "image"]
    assert len(photos) == 20 and photos[-3]["filename"] == "59.png"
    assert all(int(p["filename"].split(".")[0]) >= 40 for p in photos[:-2])
    assert [base64.b64decode(p["base64"]) for p in photos[-2:]] == [fixture_png("2"), fixture_png("27")]
    assert store.get_media.await_count == len(photos)


async def test_resume_after_repeated_trims_reads_the_right_page_of_each_revision(tmp_path):
    store = file_runs(tmp_path).of("local")
    thread = None
    for turn in range(12):
        log = await Trajectory.open(store)
        log.start("review", thread, OTHER, OTHER)
        thread = log.thread
        if turn in (0, 6):
            # Page widths identify both the source document and the selected page.
            data = io.BytesIO()
            with pypdfium2.PdfDocument.new() as doc:
                for page in range(1, 121):
                    doc.new_page(400 + 100 * turn + page, 792)
                doc.save(data)
            message = user(f"Revision {turn}", upload("ledger.pdf", data.getvalue(), PDF, pages=120))
        else:
            message = user("Continue.")
        await log.input(message, MAIN)
        await log.model(reply("Recorded.", 110_000), MAIN)
        log.end("replied", "Recorded.")

    store = file_runs(tmp_path).of("local")
    history = (await take_up(store, thread)).messages
    history.append(user("Compare both ledgers."))
    assert due_now(history) == len(history) - 1
    assert not any(files(m) for m in shaped(history))  # no summary yet, and the old pages are not shown
    hits = await read_history.ainvoke({"state": {"messages": history}, "query": "ledger.pdf", "role": "user"})
    assert hits.index("[13 user] Revision 6") < hits.index("[1 user] Revision 0")
    lookup = reading(store, thread, history)
    calls = [call(f"read-{n}", READ_ATTACHMENT, name="ledger.pdf", message=n, first_page=87, last_page=87)
             for n in (1, 13)]
    history.append(reply("", 4_000, *calls))
    for c in calls:
        history.append(await lookup(call_id=c["id"], **c["args"]))
    sent = await loaded(store, thread, shaped(history))
    for result, width in zip(sent[-2:], (487, 1087), strict=True):
        with pypdfium2.PdfDocument(base64.b64decode(result.content[1]["base64"])) as part:
            assert len(part) == 1 and part[0].get_width() == width


async def test_repeated_trims_preserve_parallel_results_and_allow_searching_the_first_batch():
    messages = [user("West: draft only."), reply("OK", 200)]
    points = set()
    for batch in range(12):
        calls = [call(f"{batch}-{i}", "read_conversation", id=f"record-{batch}-{i}") for i in range(7)]
        messages += [user(f"Review batch {batch}."), reply("", 1000, *calls)]
        for c in calls:
            text = "record " * 1200 + f"ref {c['id']} verified" + " detail" * 1200
            messages.append(ToolMessage(text, name=c["name"], tool_call_id=c["id"]))
        if (point := due_now(messages[:-8])) is not None:  # as CompactionMiddleware does once the batch's request arrives
            messages.insert(len(messages) - 8, summary(messages[point], f"Summary {batch}."))
            points.add(point)
        sent = shaped(messages, INPUT_LIMIT - 2_000)
        assert sum(map(message_tokens, sent)) <= INPUT_LIMIT - 2_000
        assert sent[-8:] == messages[-8:]
        assert [c["id"] for m in sent if isinstance(m, AIMessage) for c in m.tool_calls] == [
            m.tool_call_id for m in sent if isinstance(m, ToolMessage)]
        messages.append(reply("OK", 2_000 + sum(map(message_tokens, sent))))
    assert len(points) > 2
    assert all(m.text != notes.HISTORY_TRIMMED for m in sent)
    assert "Summary" in sent[0].text
    assert not any("ref 0-3 verified" in m.text for m in sent)
    state = {"messages": messages}
    assert "ref 0-3 verified" in await read_history.ainvoke({"state": state, "query": "ref 0-3", "role": "tool"})
    assert "draft only" in await read_history.ainvoke({"state": state, "query": "West", "role": "user"})


def test_a_short_instruction_survives_when_its_pdf_has_to_go():
    original = user("Draft only.", pdf("letter.pdf", 14))
    messages = [original, reply("OK", 52_000), user("Review the export."),
                reply("", 53_000, call("a", "lookup")), ToolMessage("row" * 160_000, tool_call_id="a")]
    sent = shaped(messages)
    assert "Draft only." in sent[1].text and notes.UPLOADS_TRIMMED in sent[1].text
    assert not files(sent[1]) and files(original)
    assert sent[-2:] == messages[-2:]
    assert sum(map(message_tokens, sent)) <= INPUT_LIMIT
