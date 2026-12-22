"""A model reply's words with the sources they cite, and the web searches the reply ran."""

from urllib.parse import urlsplit

from langchain_core.messages import AIMessage


def reply_text(message: AIMessage, partial: bool = False) -> str:
    """A reply's words with a link to each cited source the words don't already link, after the words that cite it.
    Words before and after a web search are separate paragraphs. Of a reply still being written (`partial`), the last
    block's sources wait for its end, so the words written so far only ever grow."""
    blocks = message.content_blocks
    parts, linked, searched = [], set(), False
    for index, block in enumerate(blocks):
        if block["type"] in ("server_tool_call", "server_tool_result"):
            searched = True
        if block["type"] != "text":
            continue
        if searched and parts and block["text"]:
            parts.append("\n\n")
        searched = False
        parts.append(block["text"])
        if partial and index == len(blocks) - 1:
            break
        # Words written later don't count: the words so far must stay as they are.
        written = "".join(parts)
        for note in block.get("annotations") or []:
            url = note.get("url") if note.get("type") == "citation" else None
            if url and url not in linked and f"]({url}" not in written and (host := citable(url)):
                linked.add(url)
                # A page's title can't close the link or open one of its own.
                title = " ".join(str(note.get("title") or "").translate(UNSAFE_IN_TITLE).split())[:120]
                parts.append(f' ([{host}](<{url}> "{title}"))' if title else f" ([{host}](<{url}>))")
    return "".join(parts)


UNSAFE_IN_TITLE = str.maketrans({'"': "'", "\\": None, "[": "(", "]": ")"})


def citable(url: str) -> str | None:
    """The host to show for a source's link, or None if the link can't be written safely."""
    try:
        parts = urlsplit(url)
        host = parts.hostname
    except ValueError:  # a malformed address, such as an unclosed IPv6 bracket
        return None
    if parts.scheme not in ("http", "https") or not host or any(char in url for char in " <>\n"):
        return None
    return host.removeprefix("www.")


def web_sources(message: AIMessage) -> list[dict]:
    """The pages a reply's web searches found, each once: url and title ("" where the provider gives none). LangChain's
    standard blocks leave out OpenAI's list, so the provider's own blocks are read."""
    found: dict[str, str] = {}
    for block in message.content if isinstance(message.content, list) else []:
        if not isinstance(block, dict):
            continue
        if block.get("type") == "web_search_tool_result" and isinstance(block.get("content"), list):
            pages = block["content"]
        elif block.get("type") == "web_search_call":
            pages = (block.get("action") or {}).get("sources") or []
        else:
            continue
        for page in pages:
            url = page.get("url") if isinstance(page, dict) else None
            if isinstance(url, str) and citable(url) and url not in found:
                found[url] = str(page.get("title") or "")
    return [{"url": url, "title": title} for url, title in found.items()]


def web_searching(message: AIMessage) -> bool:
    """Whether a hosted web search the reply started has yet to bring its results."""
    blocks = message.content_blocks
    started = {block.get("id") for block in blocks if block["type"] in ("server_tool_call", "server_tool_call_chunk")}
    return bool(started - {block.get("tool_call_id") for block in blocks if block["type"] == "server_tool_result"})


def web_search_calls(message: AIMessage) -> list[dict]:
    """The web searches a reply ran: not opening or reading a page, nor failing (each is billed as a search)."""
    blocks = message.content_blocks
    failed = {block.get("tool_call_id") for block in blocks
              if block["type"] == "server_tool_result" and block.get("status") == "error"}
    return [
        block for block in blocks
        if block["type"] == "server_tool_call" and block.get("name") == "web_search"
        and block.get("args", {}).get("type", "search") == "search" and block.get("id") not in failed
    ]


def web_searches(message: AIMessage) -> list[str]:
    """The queries of a reply's web searches, in order; one search may run several."""
    return [
        query for call in web_search_calls(message)
        for query in call["args"].get("queries") or [call["args"].get("query")] if isinstance(query, str) and query
    ]
