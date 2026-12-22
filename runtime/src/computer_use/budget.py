"""Local estimates used before loading files. The provider measures the actual input after each call."""

import json

from langchain_core.messages import AIMessage, BaseMessage, ToolMessage
from langchain_core.utils.function_calling import convert_to_openai_tool

from computer_use.files.media import MEDIA_TYPES, PDF
from computer_use.tools.common import is_media

PAGE_TOKENS, IMAGE_TOKENS = 3_500, 1_600
MAX_IMAGES = 20  # larger batches of images can be resized by the provider
# The same for every model: a spending limit well under each offered model's window.
INPUT_LIMIT = 200_000  # the most one request sends
COMPACT_AT = 100_000  # input past which the earlier turns become a summary; all media shown together stay under it
UPLOAD_LIMIT = COMPACT_AT // 2  # one message's attachments, and one read: two fit side by side
READ_PAGES = UPLOAD_LIMIT // PAGE_TOKENS


def tokens_of(block: dict) -> int:
    """Approximate cost of an image or PDF. Files opened only by code never reach the model."""
    if block.get("mime_type") == PDF:
        return PAGE_TOKENS * block.get("pages", 1)
    return IMAGE_TOKENS if block.get("mime_type") in MEDIA_TYPES else 0


def text_tokens(text: str) -> int:
    """About a token per three bytes."""
    return ((len(text) if text.isascii() else len(text.encode())) + 2) // 3


def serialized_tokens(data) -> int:
    return text_tokens(json.dumps(data, ensure_ascii=False, default=str))


def reply_tokens(message: AIMessage) -> int:
    # The transmitted reasoning blob can be far larger than the original answer in tokens. Results of a hosted tool,
    # such as a web search, are written by the provider, not the model, and are sent back as input.
    output = (message.usage_metadata or {}).get("output_tokens", 0)
    if output and isinstance(message.content, list):
        output += sum(serialized_tokens(block) for block in message.content
                      if isinstance(block, dict) and str(block.get("type", "")).endswith("_tool_result"))
    return output


def message_tokens(message: BaseMessage) -> int:
    # Count provider-visible blocks (including reasoning), never base64, tool artifacts or log metadata.
    cost = 12
    if (isinstance(message, AIMessage) and (output := reply_tokens(message))
            and (isinstance(message.content, str) or not any(map(is_media, message.content)))):
        return cost + output
    if isinstance(message.content, str):
        cost += text_tokens(message.content)
    else:
        for block in message.content:
            if is_media(block):
                cost += tokens_of(block) + 12
            elif isinstance(block, str):
                cost += text_tokens(block)
            else:
                cost += serialized_tokens(block)
    if isinstance(message, AIMessage) and message.tool_calls:
        cost += serialized_tokens(message.tool_calls)
    if isinstance(message, ToolMessage):
        cost += text_tokens(message.tool_call_id)
    return cost


def tool_tokens(tools) -> int:
    """Tool schemas are fixed for one agent invocation."""
    return sum(serialized_tokens(convert_to_openai_tool(tool)) + 16 for tool in tools)
