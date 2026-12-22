import asyncio

from langchain_core.messages import AIMessageChunk

from computer_use.streaming import Draft
from computer_use.replies import reply_text
from computer_use.streaming import Live, LiveStream


async def test_queued_text_survives_clear_and_run_completion_for_each_viewer():
    draft = Draft()
    with draft.stream.subscribe() as first, draft.stream.subscribe() as second:
        draft.add("call1", said("Hello "))
        draft.add("call1", said("world."))
        draft.stream.record({"type": "model", "text": draft.text})
        draft.clear()
        draft.stream.record({"type": "end"})
        draft.stream.close()
        assert draft.text == ""
        for reader in (first, second):
            items = [await reader.get() for _ in range(5)]
            assert [x.kind for x in items] == ["draft", "delta", "line", "line", "done"]
            assert "".join(x.data["text"] for x in items[:2]) == "Hello world."
            assert [x.index for x in items[2:4]] == [0, 1]
    assert not draft.stream.subscribers


async def test_slow_reader_resyncs_without_blocking_or_consuming_another_viewers_data():
    stream = LiveStream(limit=32)
    with stream.subscribe() as slow, stream.subscribe() as fast:
        for _ in range(4):
            stream.publish("delta", {"text": "12345678"})
            assert (await fast.get()).data["text"] == "12345678"
        assert (await slow.get()).kind == "resync"
        assert slow not in stream.subscribers and fast in stream.subscribers


async def test_disconnect_removes_subscription_and_late_subscriber_does_not_wait():
    stream = LiveStream()
    with stream.subscribe():
        assert len(stream.subscribers) == 1
    assert not stream.subscribers
    stream.close()
    with stream.subscribe() as reader:
        assert (await asyncio.wait_for(reader.get(), 0.1)).kind == "done"


async def test_new_call_starts_a_new_draft_without_discarding_previous_queued_events():
    draft = Draft()
    with draft.stream.subscribe() as reader:
        draft.add("one", said("First."))
        draft.stream.record({"type": "model", "text": "First."})
        draft.clear()
        draft.add("two", said("Second."))
        assert [((item := await reader.get()).kind, item.data["text"]) for _ in range(3)] == [
            ("draft", "First."), ("line", "First."), ("draft", "Second.")
        ]


async def test_a_run_is_watched_from_open_to_close_with_the_reply_so_far():
    live, draft = Live(), Draft()
    with live.watch("r1") as view:
        assert view is None
    live.open("r1", draft)
    draft.add("call1", said("Hello "))
    with live.watch("r1") as view:
        assert view.draft["text"] == "Hello "
        live.publish("r1", {"type": "note"})
        live.publish("r2", {"type": "note"})  # not open: nobody watches it
        live.close("r1")
        assert [(await view.updates.get()).kind for _ in range(2)] == ["line", "done"]
    with live.watch("r1") as view:
        assert view is None


def said(text: str) -> AIMessageChunk:
    return AIMessageChunk(content=text)


async def test_a_web_search_and_its_sources_show_while_the_reply_is_written_as_it_will_be_logged():
    cited = {"type": "web_search_result_location", "url": "https://example.org/h", "title": "Hours",
             "encrypted_index": "I", "cited_text": "9:00"}
    pieces = [
        {"type": "text", "text": "I'll look.", "index": 0},
        {"type": "server_tool_use", "id": "s1", "name": "web_search", "input": {"query": "hours"}, "index": 1},
        {"type": "web_search_tool_result", "tool_use_id": "s1", "index": 2, "content": [
            {"type": "web_search_result", "url": "https://example.org/h", "title": "Hours", "encrypted_content": "E"},
        ]},
        {"type": "text", "text": "Open at ", "citations": [cited], "index": 3},
        {"type": "text", "text": "nine.", "index": 3},
        {"type": "text", "text": " See https://example.org/h", "index": 4},
    ]
    live, draft = Live(), Draft()
    live.open("r1", draft)
    with live.watch("r1") as view:
        for piece in pieces:
            draft.add("call1", AIMessageChunk(content=[piece], response_metadata={"model_provider": "anthropic"}))
        with live.watch("r1") as joined:
            assert joined.draft["sources"] == [{"url": "https://example.org/h", "title": "Hours"}]
        shown = [await view.updates.get() for _ in range(6)]
    assert [(item.kind, item.data.get("searching"), item.data.get("searches")) for item in shown[:3]] == [
        ("draft", False, []), ("draft", True, ["hours"]), ("draft", False, ["hours"]),
    ]
    # Sources wait for the end of the words that cite them, and stay when later words name them too: the words only
    # grow.
    assert [item.kind for item in shown[3:]] == ["delta"] * 3
    assert draft.text == reply_text(draft.reply) == (
        'I\'ll look.\n\nOpen at nine. ([example.org](<https://example.org/h> "Hours")) See https://example.org/h'
    )


async def test_a_resumed_reply_follows_its_paused_part_rather_than_merging_into_it():
    # Each call's blocks count from 0, so the resuming call's would land in the paused one's by index.
    draft = Draft()
    for call, piece in [
        ("a", {"type": "text", "text": "Looking.", "index": 0}),
        ("a", {"type": "server_tool_use", "id": "s1", "name": "web_search", "input": {"query": "hours"}, "index": 1}),
        ("b", {"type": "web_search_tool_result", "tool_use_id": "s1", "index": 0, "content": [
            {"type": "web_search_result", "url": "https://example.org/h", "title": "Hours", "encrypted_content": "E"},
        ]}),
        ("b", {"type": "text", "text": "Nine.", "index": 1}),
    ]:
        draft.add("call1", AIMessageChunk(content=[piece], id=call, response_metadata={"model_provider": "anthropic"}))
    assert draft.text == "Looking.\n\nNine."
    assert draft.snapshot()["searches"] == ["hours"] and not draft.snapshot()["searching"]
