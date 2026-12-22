"""Offline check that screenshots in tool results are serialized as image content per provider.

Uses each integration's private `_get_request_payload`, so a dependency upgrade
that changes serialization fails here before it costs a real model call.
"""

import json

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage, message_to_dict

from computer_use.agent.models import build_chat_model, web_search
from computer_use.config import Choice
from conftest import restore
from computer_use.agent.computer_agent import ComputerAgent
from computer_use.tools.tasks import handover_tools, TaskTool
from computer_use.agent.plan import Plan
from computer_use.tools.plan import plan_tool


def _payload(settings, conversation, spec):
    settings.anthropic_api_key = "sk-offline"
    settings.openai_api_key = "sk-offline"
    tools, messages = conversation
    bound = build_chat_model(Choice(spec, "high"), settings).bind_tools(tools)
    return bound.bound._get_request_payload(messages, **bound.kwargs)


def test_anthropic_puts_image_inside_tool_result(settings, observe_conversation):
    payload = _payload(settings, observe_conversation, "anthropic:claude-opus-5-5")

    assert payload["output_config"] == {"effort": "high"}
    # Thinking blocks whose conversation changed under them (pruned screenshots) are dropped, not an error.
    assert payload["thinking"]["block_binding"] == {"prefix_mismatch_behavior": "drop_block"}
    assert payload["betas"] == ["thinking-binding-controls-2026-08-01"]
    assert payload["cache_control"] == {"type": "ephemeral"}
    tool_result = payload["messages"][-1]["content"][0]
    assert tool_result["type"] == "tool_result"
    assert tool_result["tool_use_id"] == "call_observe"
    image = tool_result["content"][1]
    assert image["type"] == "image"
    assert image["source"]["type"] == "base64"
    assert image["source"]["media_type"] == "image/png"


def test_anthropic_caches_the_system_prompt_apart_from_the_conversation(settings, observe_conversation):
    # Pruning screenshots changes the conversation, never what comes before it: the system prompt keeps its own entry.
    tools, messages = observe_conversation
    sections = SystemMessage(content=[{"type": "text", "text": "Rules."}, {"type": "text", "text": "\n\nSkills."}])
    payload = _payload(settings, (tools, [sections, *messages]), "anthropic:claude-sonnet-5-5")
    assert payload["system"] == [
        {"type": "text", "text": "Rules."},
        {"type": "text", "text": "\n\nSkills.", "cache_control": {"type": "ephemeral"}},
    ]
    payload = _payload(settings, (tools, [SystemMessage("Rules."), *messages]), "anthropic:claude-sonnet-5-5")
    assert payload["system"] == [{"type": "text", "text": "Rules.", "cache_control": {"type": "ephemeral"}}]
    assert payload["cache_control"] == {"type": "ephemeral"}  # and the conversation, up to its newest block


def test_anthropic_gets_a_failed_result_with_the_screen_as_a_plain_one(settings, observe_conversation):
    # Anthropic takes only text in a result marked an error; ours carry the screen, so the mark goes, the text stays.
    tools, messages = observe_conversation
    failed = messages[-1].model_copy(update={"status": "error"})
    payload = _payload(settings, (tools, [*messages[:-1], failed]), "anthropic:claude-haiku-5-5")

    tool_result = payload["messages"][-1]["content"][0]
    assert "is_error" not in tool_result and tool_result["content"][1]["type"] == "image"
    text_only = ToolMessage("Not executed: no such key.", tool_call_id="call_observe", name="observe", status="error")
    payload = _payload(settings, (tools, [*messages[:-1], text_only]), "anthropic:claude-haiku-5-5")
    assert payload["messages"][-1]["content"][0]["is_error"] is True


def test_openai_responses_puts_image_inside_function_call_output_at_original_resolution(settings, observe_conversation):
    tools, messages = observe_conversation
    # A run starts with the screen in the first user message, then gets one in every tool result.
    first_screen = HumanMessage(content=messages[-1].content)
    payload = _payload(settings, (tools, [first_screen, *messages[1:]]), "openai:gpt-6.1-sol")

    assert payload["reasoning"] == {"effort": "high"}
    user, output = payload["input"][0], payload["input"][-1]
    assert output["type"] == "function_call_output"
    assert output["call_id"] == "call_observe"
    image = output["output"][1]
    assert image["type"] == "input_image"
    assert image["image_url"].startswith("data:image/png;base64,")
    images = [block for block in [*user["content"], *output["output"]] if block["type"] == "input_image"]
    assert len(images) == 2
    assert all(image["detail"] == "original" for image in images)


def test_model_calls_time_out_instead_of_hanging(settings):
    settings.anthropic_api_key = settings.openai_api_key = "sk-offline"
    openai = build_chat_model(Choice("openai:gpt-6.1-sol", "low"), settings)
    anthropic = build_chat_model(Choice("anthropic:claude-opus-5-5", "high"), settings)
    assert (openai.request_timeout, openai.max_retries) == (120, 2)
    assert (anthropic.default_request_timeout, anthropic.max_retries) == (120, 2)


def test_only_a_model_built_to_stream_streams(settings):
    # The main agent's (agent.main_agent): streaming it would stream the subagents' calls under it too, unless they say no.
    settings.anthropic_api_key = settings.openai_api_key = "sk-offline"
    for spec in ("openai:gpt-6-luna", "anthropic:claude-opus-5-5"):
        assert build_chat_model(Choice(spec, "high"), settings).disable_streaming is True
        assert build_chat_model(Choice(spec, "high"), settings, stream=True).disable_streaming is False


def test_openai_is_offered_the_hand_over_tools_and_left_to_choose_among_them(settings):
    settings.openai_api_key = "sk-offline"
    desktop = TaskTool(ComputerAgent.agent, ComputerAgent.about, None)  # schema only
    tools = handover_tools([desktop], background=None, user=None)
    bound = build_chat_model(Choice("openai:gpt-6-luna", "high"), settings).bind_tools(tools)
    payload = bound.bound._get_request_payload([HumanMessage("open Notepad")], **bound.kwargs)

    assert "tool_choice" not in payload  # a message for the desktop is not forced (prompts.computer computers_named)
    # Without a code runner, start_task offers only the computer agent.
    assert [each["name"] for each in payload["tools"]] == ["start_task", "tell_task", "stop_task"]
    assert list(payload["tools"][0]["parameters"]["properties"]) == ["agent", "title", "task", "steps"]
    assert payload["tools"][0]["parameters"]["properties"]["agent"]["enum"] == ["computer"]
    assert list(payload["tools"][2]["parameters"]["properties"]) == ["task_id"]


def test_openai_is_offered_a_plan_of_steps_each_with_an_id_and_a_title(settings):
    settings.openai_api_key = "sk-offline"
    bound = build_chat_model(Choice("openai:gpt-6-luna", "high"), settings).bind_tools([plan_tool(Plan(), lambda: None)])
    payload = bound.bound._get_request_payload([HumanMessage("Plan it.")], **bound.kwargs)

    (offered,) = payload["tools"]
    step = offered["parameters"]["properties"]["steps"]["items"]
    assert offered["name"] == "write_plan" and list(offered["parameters"]["properties"]) == ["steps"]
    assert list(step["properties"]) == ["id", "title", "done_when", "needs", "done", "reopen"]
    assert step["required"] == ["id", "title"]


async def test_openai_responses_gets_back_an_update_before_a_call_as_commentary_after_the_log_restores_it(settings, store):
    """OpenAI asks for each message's phase back as it came: an update the agent sends before its tool calls taken
    for its final answer can end its turn early. The log keeps the message as the model gave it (agent.trajectory)."""
    settings.openai_api_key = "sk-offline"
    update = AIMessage(
        content=[{"type": "text", "text": "Opening File Explorer to read C:.", "phase": "commentary", "id": "msg_1"}],
        tool_calls=[{"id": "call_1", "name": "key", "args": {"text": "win+e"}, "type": "tool_call"}],
    )
    answer = AIMessage(content=[{"type": "text", "text": "C: has 41 GB free.", "phase": "final_answer", "id": "msg_2"}])
    messages = [HumanMessage("How much space is left on C:?"), update, ToolMessage("Pressed win+e.", tool_call_id="call_1"),
                answer, HumanMessage("Thanks.")]
    restored = [await restore(store, "r1", message_to_dict(message)) for message in messages]

    payload = build_chat_model(Choice("openai:gpt-6-luna", "high"), settings)._get_request_payload(restored)

    said = [item for item in payload["input"] if item.get("type") == "message" and item.get("role") == "assistant"]
    assert [(item["content"][0]["text"], item["phase"]) for item in said] == [
        ("Opening File Explorer to read C:.", "commentary"), ("C: has 41 GB free.", "final_answer"),
    ]


def test_a_reply_goes_to_another_provider_as_its_words_with_linked_sources(settings):
    # A provider's reasoning and hosted search records are its own; its citations become links in the words.
    claude = AIMessage(content=[
        {"type": "server_tool_use", "id": "s1", "name": "web_search", "input": {"query": "q"}},
        {"type": "web_search_tool_result", "tool_use_id": "s1", "content": [
            {"type": "web_search_result", "url": "https://example.org/", "title": "Ex", "encrypted_content": "E"},
        ]},
        {"type": "text", "text": "Open at nine.", "citations": [{
            "type": "web_search_result_location", "url": "https://example.org/", "title": "Ex",
            "encrypted_index": "I", "cited_text": "9:00",
        }]},
    ], response_metadata={"model_provider": "anthropic"})
    gpt = AIMessage(content=[
        {"type": "web_search_call", "id": "ws_1", "status": "completed", "action": {"type": "search", "query": "q"}},
        {"type": "text", "text": "Closed on Monday."},
    ], response_metadata={"model_provider": "openai"})
    messages = [HumanMessage("Look it up."), claude, gpt, HumanMessage("And?")]

    to_openai = json.dumps(_payload(settings, ([web_search("openai:gpt-6.1-terra")], messages), "openai:gpt-6.1-terra"))
    to_claude = json.dumps(_payload(settings, ([web_search("anthropic:claude-opus-5-5")], messages),
                                    "anthropic:claude-opus-5-5"))

    link = 'Open at nine. ([example.org](<https://example.org/> \\"Ex\\"))'
    assert link in to_openai and "encrypted" not in to_openai and "web_search_call" in to_openai
    assert "Closed on Monday." in to_claude and "web_search_call" not in to_claude
    assert '"encrypted_content": "E"' in to_claude and '"encrypted_index": "I"' in to_claude


def test_a_reply_of_another_provider_with_nothing_to_say_is_left_out(settings):
    paused = AIMessage(content=[
        {"type": "server_tool_use", "id": "s1", "name": "web_search", "input": {"query": "q"}},
    ], response_metadata={"model_provider": "anthropic"})
    payload = _payload(settings, ([], [HumanMessage("Look it up."), paused, HumanMessage("And?")]), "openai:gpt-6.1-terra")
    assert "server_tool_use" not in json.dumps(payload) and len(payload["input"]) == 2


def test_a_hosted_search_that_never_ran_is_left_out_unless_it_is_being_resumed(settings):
    # A reply can stop for our tools before its own search runs; the API refuses a search call without its result.
    search = {"type": "server_tool_use", "id": "s1", "name": "web_search", "input": {"query": "q"}}
    stopped = AIMessage(content=[
        {"type": "tool_use", "id": "call_1", "name": "start_task", "input": {}}, search,
    ], tool_calls=[{"id": "call_1", "name": "start_task", "args": {}}], response_metadata={"model_provider": "anthropic"})
    messages = [HumanMessage("Work it out and look it up."), stopped, ToolMessage("Started.", tool_call_id="call_1")]
    sent = _payload(settings, ([], messages), "anthropic:claude-sonnet-5-5")["messages"]
    assert [block["type"] for block in sent[1]["content"]] == ["tool_use"]

    # A paused reply goes back as it came, its search still running.
    paused = AIMessage(content=[search], response_metadata={"model_provider": "anthropic"})
    sent = _payload(settings, ([], [HumanMessage("Look it up."), paused]), "anthropic:claude-sonnet-5-5")["messages"]
    assert sent[-1]["content"][0]["type"] == "server_tool_use"

    # One left paused earlier has nothing to send: it goes, and the user's turns around it join.
    sent = _payload(settings, ([], [HumanMessage("Look it up."), paused, HumanMessage("And?")]),
                    "anthropic:claude-sonnet-5-5")["messages"]
    assert [message["role"] for message in sent] == ["user"]
    assert "Look it up." in json.dumps(sent) and "And?" in json.dumps(sent)
