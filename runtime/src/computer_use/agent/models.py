"""Builds chat models and resolves model and effort choices."""

from collections.abc import Iterable

from langchain_anthropic import ChatAnthropic
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_openai import ChatOpenAI

from computer_use.agent.catalog import MODELS
from computer_use.config import FOLLOW, Choice, Settings
from computer_use.replies import reply_text


# Timeout and retries are bounded so an unresponsive request can't hold a run for many minutes.
MODEL_TIMEOUT = 120
MODEL_RETRIES = 2


class FullResolutionChatOpenAI(ChatOpenAI):
    """Sends screenshots with detail="original" to preserve pixel coordinates, and another provider's replies as
    their words."""

    def _get_request_payload(self, input_, *, stop=None, **kwargs) -> dict:
        input_ = others_as_text(self._convert_input(input_).to_messages(), "openai")
        payload = super()._get_request_payload(input_, stop=stop, **kwargs)
        for item in payload.get("input", []):
            blocks = item.get("output") if item.get("type") == "function_call_output" else item.get("content")
            for block in blocks if isinstance(blocks, list) else []:
                if block.get("type") == "input_image":
                    block.setdefault("detail", "original")
        return payload


class AgentChatAnthropic(ChatAnthropic):
    """Marks the system prompt for caching: the conversation's mark moves with its newest block, but this one survives
    screenshot pruning. Drops is_error from failed tool results with screenshots: error results take only text, and
    the message still explains the failure. Sends another provider's replies as their words. Leaves out a hosted tool
    call that never ran, as when the reply stopped for one of ours first: the API refuses one without its result."""

    def _get_request_payload(self, input_, *, stop=None, **kwargs) -> dict:
        input_ = others_as_text(self._convert_input(input_).to_messages(), "anthropic")
        payload = super()._get_request_payload(input_, stop=stop, **kwargs)
        if system := payload.get("system"):
            blocks = [{"type": "text", "text": system}] if isinstance(system, str) else system
            blocks[-1]["cache_control"] = {"type": "ephemeral"}
            payload["system"] = blocks
        for message in payload.get("messages", []):
            for block in message["content"] if isinstance(message.get("content"), list) else []:
                if block.get("type") == "tool_result" and block.get("is_error") and isinstance(block.get("content"), list):
                    if any(part.get("type") != "text" for part in block["content"]):
                        del block["is_error"]
        payload["messages"] = without_unrun_calls(payload.get("messages", []))
        return payload


def without_unrun_calls(messages: list[dict]) -> list[dict]:
    """The messages without hosted tool calls that have no result. The last is a paused reply being resumed, whose
    call runs on: it stays. A reply left with nothing goes, and the turns around it join."""
    kept = []
    for index, message in enumerate(messages):
        content = message.get("content")
        if index < len(messages) - 1 and message.get("role") == "assistant" and isinstance(content, list):
            ran = {block.get("tool_use_id") for block in content if block.get("type", "").endswith("_tool_result")}
            content = [block for block in content if block.get("type") != "server_tool_use" or block.get("id") in ran]
            if not content:
                continue
            message = {**message, "content": content}
        if kept and kept[-1]["role"] == message["role"]:
            kept[-1] = {**kept[-1], "content": [*as_blocks(kept[-1]["content"]), *as_blocks(message["content"])]}
            continue
        kept.append(message)
    return kept


def as_blocks(content) -> list:
    return [{"type": "text", "text": content}] if isinstance(content, str) else content


def others_as_text(input_, provider: str) -> list[BaseMessage]:
    """Replies another provider wrote, as their words with linked sources and their tool calls: its reasoning and
    hosted tool records are its own. One left with neither, such as a paused search, goes."""
    sent = []
    for message in input_:
        if isinstance(message, AIMessage) and message.response_metadata.get("model_provider", provider) != provider:
            if not (text := reply_text(message)) and not message.tool_calls:
                continue
            message = AIMessage(content=text, tool_calls=message.tool_calls, id=message.id)
        sent.append(message)
    return sent


# Effort levels, lowest first, as LangChain names them for every provider.
LEVELS = ("none", "minimal", "low", "medium", "high", "xhigh", "max")
# For models not in the catalog: what every reasoning model of both providers accepts.
COMMON_EFFORTS = ("low", "medium", "high")
MAIN_AGENT = "main"

# The most a Claude reply may write; its API requires a number.
MAX_OUTPUT = 16_000
# Screenshot pruning rewrites the prompt prefix and invalidates later thinking signatures. Dropping mismatched blocks
# makes Claude reason again; it needs the beta below.
THINKING = {"type": "adaptive", "display": "summarized", "block_binding": {"prefix_mismatch_behavior": "drop_block"}}
BETAS = ["thinking-binding-controls-2026-08-01"]
# The web search each connection hosts, offered to the main agent only. A connection without one gets no web search.
WEB_SEARCH = {
    "openai": {"type": "web_search"},
    "anthropic": {"type": "web_search_20250305", "name": "web_search"},
}


def web_search(spec: str) -> dict | None:
    return WEB_SEARCH.get(spec.partition(":")[0])


def offered(settings: Settings) -> tuple[str, ...]:
    return tuple(dict.fromkeys(spec for spec in (*MODELS, settings.main_model, settings.computer_model) if spec))


def unavailable(settings: Settings, spec: str) -> str | None:
    """Why the model can't be used, as a code the page turns into text. None if it can."""
    if not getattr(settings, f"{spec.partition(':')[0]}_api_key", None):
        return "no_api_key"
    return None


def efforts(spec: str) -> tuple[str, ...]:
    return MODELS[spec].efforts if spec in MODELS else COMMON_EFFORTS


def clamp(effort: str, levels: tuple[str, ...]) -> str:
    """The highest supported effort at or below this one, or the lowest available."""
    rank = LEVELS.index(effort) if effort in LEVELS else len(LEVELS)
    below = [level for level in levels if LEVELS.index(level) <= rank]
    return below[-1] if below else levels[0]


def starting(settings: Settings, agents: Iterable[str] = ()) -> dict[str, dict[str, str]]:
    """Each agent's model and effort before the user chooses. Other agents, and unset computer settings, FOLLOW."""
    start = {
        MAIN_AGENT: {"model": settings.main_model, "effort": settings.main_effort},
        "computer": {"model": settings.computer_model or FOLLOW, "effort": settings.computer_effort or FOLLOW},
    }
    return start | {agent: {"model": FOLLOW, "effort": FOLLOW} for agent in agents if agent not in start}


def chosen(settings: Settings, agent: str, choices: dict[str, dict[str, str]] | None = None) -> Choice:
    """An agent's model and effort for a run: the user's choice, else `starting`. FOLLOW, or a model not offered or
    without an API key, falls back to the main agent's. The page does the same (clients/web/src/lib/choices.ts)."""
    start = starting(settings, (agent,))
    models = [spec for spec in offered(settings) if unavailable(settings, spec) is None]

    def of(name: str) -> dict[str, str]:
        return start[name] | (choices or {}).get(name, {})

    main = of(MAIN_AGENT)
    model = main["model"] if main["model"] in models else settings.main_model
    effort = main["effort"]
    if agent != MAIN_AGENT:
        own = of(agent)
        model = own["model"] if own["model"] != FOLLOW and own["model"] in models else model
        effort = own["effort"] if own["effort"] != FOLLOW else effort
    return Choice(model, clamp(effort, efforts(model)))


def build_chat_model(choice: Choice, settings: Settings, stream: bool = False) -> BaseChatModel:
    """Only the main agent's model streams; otherwise every model call under it, subagents' too, would stream."""
    provider, _, name = choice.model.partition(":")
    if not name:
        raise ValueError(f"Model spec must look like 'provider:model', got {choice.model!r}")

    if provider == "openai":
        kwargs: dict = {
            "model": name,
            "use_responses_api": True,
            # The pages each hosted web search found, for the page's list of sources.
            "include": ["web_search_call.action.sources"],
            "reasoning_effort": choice.effort,
            "timeout": MODEL_TIMEOUT,
            "max_retries": MODEL_RETRIES,
            "disable_streaming": not stream,
        }
        if settings.openai_api_key:
            kwargs["api_key"] = settings.openai_api_key
        return FullResolutionChatOpenAI(**kwargs)

    if provider == "anthropic":
        kwargs = {
            "model": name,
            "max_tokens": MAX_OUTPUT,
            "reasoning_effort": choice.effort,
            "thinking": THINKING,
            "betas": BETAS,
            # Anthropic caches only up to a marked block, so mark the prompt's end on every call. The system prompt
            # has its own mark (AgentChatAnthropic).
            "model_kwargs": {"cache_control": {"type": "ephemeral"}},
            "timeout": MODEL_TIMEOUT,
            "max_retries": MODEL_RETRIES,
            "disable_streaming": not stream,
        }
        if settings.anthropic_api_key:
            kwargs["api_key"] = settings.anthropic_api_key
        return AgentChatAnthropic(**kwargs)

    raise ValueError(f"Unsupported model provider {provider!r}")

