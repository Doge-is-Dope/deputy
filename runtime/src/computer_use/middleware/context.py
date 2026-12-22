"""What the main agent's model is sent, without editing the history (main_fit). Once the input passes COMPACT_AT,
the turns before the user's newest message (or before what the model has yet to read) become a summary, written by
the main model and logged as a runtime note (CompactionMiddleware); each call then sends the latest summary and what
came after it. The latest reads and screenshots share a media budget with uploads; their bytes load only after
selection."""

import asyncio
import base64

from langchain.agents.middleware import AgentMiddleware
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage, ToolMessage, get_buffer_string

from computer_use.agent.background import COMPACTED, COMPUTERS, REFUSED, Background, from_user, runtime_message
from computer_use.agent.plan import Plan
from computer_use.agent.trajectory import MAIN, Trajectory
from computer_use.agent.usage import usage_of
from computer_use.budget import COMPACT_AT, INPUT_LIMIT, MAX_IMAGES, UPLOAD_LIMIT, message_tokens, tokens_of
from computer_use.middleware.common import REMOVED_SCREENSHOT, prune_screenshots
from computer_use.middleware.limits import ContextOverflow, FitRequest, fit, pending_count, runtime_event
from computer_use.prompts import notes
from computer_use.prompts.compact import COMPACT_PROMPT
from computer_use.replies import reply_text
from computer_use.storage import Runs, Thread
from computer_use.tools.common import for_model, is_media


def user_uploads(message: BaseMessage, remaining: int) -> BaseMessage:
    """Keep the uploads that fit this message; name the rest."""
    if not from_user(message) or not isinstance(message.content, list):
        return message
    blocks = None
    for index, block in enumerate(message.content):
        if not is_media(block) or "filename" not in block:
            continue
        if (cost := tokens_of(block)) <= remaining:
            remaining -= cost
            continue
        if blocks is None:
            blocks = message.content.copy()
        blocks[index] = {"type": "text", "text": notes.not_shown(block["filename"], block.get("pages"))}
    return message.model_copy(update={"content": blocks}) if blocks is not None else message


def cut_point(messages: list[BaseMessage]) -> int:
    """The newest user message at which the input passed COMPACT_AT (the last measured input plus the media since) or
    which follows a refused request, after the latest summary; 0 if none. A summary resets the measure until the next
    call measures again."""
    point = tokens = 0
    refused = False
    for index, message in enumerate(messages):
        if isinstance(message, AIMessage) and message.usage_metadata is not None:
            tokens, refused = message.usage_metadata["input_tokens"], False
        elif runtime_event(message) == REFUSED:
            refused = True
        elif runtime_event(message) == COMPACTED:
            point = tokens = 0
        elif isinstance(message.content, list):
            tokens += sum(tokens_of(block) for block in user_uploads(message, UPLOAD_LIMIT).content if is_media(block))
        if from_user(message) and (refused or tokens > COMPACT_AT):
            point, refused = index, False
    return point


def compaction(messages: list[BaseMessage]) -> tuple[BaseMessage | None, int]:
    """The latest summary note and the index of the first message it leaves verbatim; (None, 0) if none."""
    for message in reversed(messages):
        if runtime_event(message) == COMPACTED:
            first = message.additional_kwargs["runtime"]["first"]
            return message, next((i for i, each in enumerate(messages) if each.id == first), 0)
    return None, 0


def due(messages: list[BaseMessage], covered: int) -> int | None:
    """Where a summary past the latest one (`covered`) should start, if one is due: at what the model had yet to read
    when the user message past COMPACT_AT arrived, kept verbatim with the call that asked for it."""
    if not (point := cut_point(messages)):
        return None
    cut = point + 1 - pending_count(messages[:point + 1], (REFUSED, "reply_stopped"))
    while cut > covered and isinstance(messages[cut], ToolMessage):
        cut -= 1
    return cut if cut > covered else None


def transcript(messages: list[BaseMessage], cut: int) -> str:
    """The text a summary is written from: the latest summary, then everything after it up to `cut`, its media
    named, its reasoning left out, bounded like any request."""
    note, covered = compaction(messages)
    span = [for_model(message) for message in messages[covered:cut] if runtime_event(message) != COMPACTED]
    span = [AIMessage(content=reply_text(message), tool_calls=message.tool_calls) if isinstance(message, AIMessage)
            else message
            for message in select_media(span, 0)]
    span = fit(span, INPUT_LIMIT - (message_tokens(note) if note else 0), main=True, pending=0)
    return get_buffer_string([*([note] if note else []), *span], format="xml")


async def summarize(model: BaseChatModel, text: str) -> AIMessage | None:
    """The summary of `text`, or None if the call failed or wrote nothing; a stop still stops."""
    try:
        reply = await model.ainvoke([SystemMessage(COMPACT_PROMPT), HumanMessage(text)])
    except Exception as error:  # the turn goes on without a summary and tries again at the next user message
        print(f"      (no summary: {type(error).__name__}: {error})", flush=True)
        return None
    return reply if reply.text.strip() else None


Place = tuple[int, int]  # a block's place: (message, block)


def _file(block: dict) -> str | None:
    """The stored file an upload or read names. Uploads and reads share one; revisions and page ranges differ."""
    return block.get("file") if "filename" in block else None


def _newest_first(messages: list[BaseMessage]) -> list[tuple[Place, dict]]:
    """The media blocks, most recent evidence first: task reports end with the final screen, uploads keep the user's
    order."""
    found = []
    for index in range(len(messages) - 1, -1, -1):
        content = messages[index].content
        if isinstance(content, list):
            positions = range(len(content))
            for pos in positions if from_user(messages[index]) else reversed(positions):
                if is_media(content[pos]):
                    found.append(((index, pos), content[pos]))
    return found


def _fitting(media: list[tuple[Place, dict]], remaining: int) -> set[Place]:
    """The places that fit the budget, in the order given; a file counts once, where it comes first. Images also
    count individually, even when a task reports several in one message."""
    met: set[str] = set()
    fit: set[Place] = set()
    images = 0
    for place, block in media:
        if (file := _file(block)) in met:
            continue
        image = block["type"] == "image"
        if (cost := tokens_of(block)) <= remaining and (not image or images < MAX_IMAGES):
            remaining -= cost
            images += image
            fit.add(place)
        if file:
            met.add(file)
    return fit


def _home(media: list[tuple[Place, dict]], remaining: int, places: list[Place]) -> Place | None:
    """The oldest of a file's `places` (oldest first) where it showed while that was its newest copy: where it has
    been showing since. None if it showed at none of them. This models earlier calls by leaving out the later copies
    only; other media that came since can make it differ once, costing a cache rebuild, never a file shown twice."""
    for n, place in enumerate(places):
        later = set(places[n + 1:])
        if place in _fitting([(each, block) for each, block in media if each not in later], remaining):
            return place
    return None


def select_media(messages: list[BaseMessage], remaining: int, keep_earlier: bool = True) -> list[BaseMessage]:
    """Prefer recent evidence. A file in several places (an upload, then a read of it) counts once, where it was last
    seen. With `keep_earlier` it shows where it has been showing, so earlier messages stay as they were sent and the
    cached prefix holds, and the later copies say it is above; a file that was showing nowhere shows where it was
    last seen, as a read that brings it back."""
    media = _newest_first(messages)
    fit = _fitting(media, remaining)
    places: dict[str, list[Place]] = {}
    for place, block in sorted(media, key=lambda each: each[0]):
        if file := _file(block):
            places.setdefault(file, []).append(place)
    homes = {file: _home(media, remaining, copies) for file, copies in places.items()
             if keep_earlier and len(copies) > 1}
    shows = {homes.get(_file(block)) or place for place, block in media if place in fit}
    shown_at = {file: place for place, block in media if place in shows and (file := _file(block))}
    result = messages.copy()
    for (index, pos), block in media:
        if (index, pos) in shows:
            continue
        if result[index] is messages[index]:
            result[index] = messages[index].model_copy(update={"content": messages[index].content.copy()})
        if "filename" not in block:
            result[index].content[pos] = REMOVED_SCREENSHOT
        else:
            above = (file := _file(block)) in shown_at and shown_at[file] < (index, pos)
            note = notes.shown_above if above else notes.not_shown
            result[index].content[pos] = {"type": "text", "text": note(block["filename"], block.get("pages"))}
    return result


def shaped(messages: list[BaseMessage], room: int = INPUT_LIMIT) -> list[BaseMessage]:
    """What the model is sent, its media still named: the latest summary and what came after it, bounded by `room`,
    what the request has left after its system prompt and tools."""
    messages = [user_uploads(for_model(message), UPLOAD_LIMIT) for message in messages]
    note, covered = compaction(messages)
    tail = [message for message in messages[covered:] if runtime_event(message) != COMPACTED]
    history = prune_screenshots([*([note] if note else []), *tail])
    pending = pending_count(tail, (REFUSED, "reply_stopped"))
    selected = select_media(history, min(COMPACT_AT, room))
    if (sent := fit(selected, room, main=True, pending=pending)) is selected:
        return sent
    # Trimmed: the cached prefix is gone, and where a file was showing may be too. Show each where it was last seen.
    return fit(select_media(history, min(COMPACT_AT, room), keep_earlier=False), room, main=True, pending=pending)


async def loaded(store: Runs, thread: Thread, messages: list[BaseMessage]) -> list[BaseMessage]:
    """The messages with their named media read in."""
    encoded: dict[str, str] = {}
    result = []
    for message in messages:
        if isinstance(message.content, list) and any(is_media(block) and "file" in block for block in message.content):
            blocks = []
            for block in message.content:
                if is_media(block) and "file" in block:
                    file = block["file"]
                    if file not in encoded:
                        encoded[file] = base64.b64encode(await store.get_media(thread, file)).decode()
                    block = {key: value for key, value in block.items() if key not in ("file", "pages")}
                    block["base64"] = encoded[file]
                blocks.append(block)
            message = message.model_copy(update={"content": blocks})
        result.append(message)
    return result


def main_fit(store: Runs, thread: Thread) -> FitRequest:
    """The main agent's: the latest summary and what follows, media selected, then their bytes read in."""
    async def shape(messages: list[BaseMessage], room: int) -> list[BaseMessage]:
        return await loaded(store, thread, shaped(messages, room))
    return FitRequest(shape)


class CompactionMiddleware(AgentMiddleware):
    """Before a model call, summarizes the earlier turns if `due` says so and logs the summary as a note, with the plan
    and the latest list of computers. A summary that fails is not tried again until the next user message. After
    ChatMiddleware, so the messages it brings in count."""

    def __init__(self, log: Trajectory, summary: BaseChatModel, plan: Plan, background: Background):
        super().__init__()
        self.log = log
        self.summary = summary  # the main model
        self.plan = plan
        self.background = background
        self.failed: int | None = None  # the user message whose summary failed

    async def abefore_model(self, state, runtime) -> dict | None:
        messages = state["messages"]
        if (point := cut_point(messages)) == self.failed or (cut := due(messages, compaction(messages)[1])) is None:
            return None
        if (note := await self.compact(messages, cut)) is None:
            self.failed = point
            return None
        return {"messages": [note]}

    async def compact(self, messages: list, cut: int) -> HumanMessage | None:
        """The logged note summarizing everything before `cut`; None if no summary came."""
        self.log.note("Summarizing the conversation so far.", "compacting")  # the page shows it until the next call
        try:
            reply = await summarize(self.summary, transcript(messages, cut))
        except asyncio.CancelledError:
            self.log.cut()
            raise
        except ContextOverflow:
            return None
        if reply is None:
            return None
        extras = []
        if steps := self.plan.view(self.background.on_steps()):
            extras.append(notes.current_plan(steps))
        lists = [m for m in messages[:cut] if runtime_event(m) == COMPUTERS]
        if lists and not any(runtime_event(m) == COMPUTERS for m in messages[cut:]):
            extras.append(notes.computers_now(lists[-1].additional_kwargs["runtime"]["listed"]))
        note = runtime_message(notes.compacted(reply.text.strip()), COMPACTED,
                               [{"type": "text", "text": text} for text in extras], first=messages[cut].id)
        return await self.log.input(note, MAIN, usage=usage_of(reply))
