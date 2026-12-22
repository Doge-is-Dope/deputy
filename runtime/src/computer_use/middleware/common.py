"""Helpers shared by the middleware."""

import asyncio

from langchain.agents.middleware import ModelRequest, ModelRetryMiddleware
from langchain_core.messages import SystemMessage

from computer_use.agent.failures import failed_in_stream
from computer_use.tools.common import is_screenshot, screenshot_blocks

# Old screenshots are pruned in batches so the prompt cache survives between prunes. Between KEEP_SCREENSHOTS and
# KEEP_SCREENSHOTS + PRUNE_EVERY - 1 images stay.
KEEP_SCREENSHOTS = 3
PRUNE_EVERY = 5
REMOVED_SCREENSHOT = {"type": "text", "text": "[earlier screenshot removed]"}

# Retries of a stream that failed partway, with the delay doubling from RETRY_DELAY up to RETRY_MAX_DELAY seconds.
STREAM_RETRIES = 5
RETRY_DELAY = 1.0
RETRY_MAX_DELAY = 30.0


def pruned(carrying: int, keep: int = KEEP_SCREENSHOTS, every: int = PRUNE_EVERY) -> int:
    """How many of the `carrying` messages with images, oldest first, lose them."""
    return (carrying - keep) // every * every if carrying > keep else 0


def without_screenshots(message):
    blocks = [REMOVED_SCREENSHOT if is_screenshot(block) else block for block in message.content]
    return message.model_copy(update={"content": blocks})


def prune_screenshots(messages: list, keep: int = KEEP_SCREENSHOTS, every: int = PRUNE_EVERY) -> list:
    result = list(messages)
    carrying = [index for index, message in enumerate(result) if screenshot_blocks(message)]
    for index in carrying[:pruned(len(carrying), keep, every)]:
        result[index] = without_screenshots(result[index])
    return result


def with_section(request: ModelRequest, section: str) -> ModelRequest:
    blocks = [*request.system_message.content_blocks] if request.system_message is not None else []
    added = {"type": "text", "text": f"\n\n{section}" if blocks else section}
    return request.override(system_message=SystemMessage(content=[*blocks, added]))


def raise_if_stopped() -> None:
    """Re-raise a stop LangGraph swallowed while cleaning up its stream between steps."""
    if (task := asyncio.current_task()) is not None and task.cancelling():
        raise asyncio.CancelledError


def retrying_failed_streams() -> ModelRetryMiddleware:
    """Retries a stream that failed partway (failures.failed_in_stream). Innermost, so other middleware sees one
    call."""
    return ModelRetryMiddleware(
        max_retries=STREAM_RETRIES, retry_on=failed_in_stream, on_failure="error",
        initial_delay=RETRY_DELAY, max_delay=RETRY_MAX_DELAY,
    )
