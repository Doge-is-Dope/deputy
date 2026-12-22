"""Attachments: uploaded first, then turned into content blocks by the message that names them. Images and PDFs go to
the model as they are; other files get a note (with a short text file's text). Tasks that open files get them through
a drop-off (dropoff.Attached): a coding task in its working folder, a computer task on its computer. The page shrinks images
to MAX_IMAGE_SIDE, so nothing here decodes them."""

import asyncio
import base64
import io
import json
import re
import uuid
from datetime import date, timedelta

from PIL import Image

from computer_use.files import FileStore, upload_key
from computer_use.files.media import BINARY, EXTENSION, IMAGES, MAX_IMAGE_SIDE, MAX_MEDIA_BYTES, MEDIA_TYPES, PDF
from computer_use.files.pdf import pages_in
from computer_use.prompts import notes

MAX_FILES = 5
# Largest file only code opens (not an image or a PDF the model reads).
MAX_KEPT = 20 * 1024 * 1024
MAX_NAME = 240  # longest file name, in bytes
# Text files up to this size are also shown in full.
MAX_SHOWN = 100 * 1024
CONTROL = re.compile(r"[\x00-\x1f\x7f]")
UPLOAD_ID = re.compile(r"(\d{8})-([0-9a-f]{32})")
# Unused uploads are erased after STALE_DAYS; the sweep looks back at most KEPT_DAYS.
STALE_DAYS, KEPT_DAYS = 2, 30


def checked(name: str, mime_type: str, data: bytes) -> str:
    """The cleaned file name, after checking type and size; ValueError says why a file is refused."""
    name = shortened(CONTROL.sub("", name.replace("\\", "/").rsplit("/", 1)[-1]).strip())
    if not name or name in (".", ".."):
        raise ValueError("a file needs a name")
    if mime_type not in MEDIA_TYPES:
        if len(data) > MAX_KEPT:
            raise ValueError(f"{name} is over {MAX_KEPT // 2**20} MB")
        return name
    if len(data) > MAX_MEDIA_BYTES:
        raise ValueError(f"{name} is over {MAX_MEDIA_BYTES // 2**20} MB")
    if mime_type == PDF:
        if not data.startswith(b"%PDF-"):
            raise ValueError(f"{name} is not a PDF")
        return name
    decoder, _ = IMAGES[mime_type]
    try:
        with Image.open(io.BytesIO(data), formats=(decoder,)) as image:
            size = image.size
    except (OSError, Image.DecompressionBombError):
        raise ValueError(f"{name} is not a {decoder} image") from None
    if max(size) > MAX_IMAGE_SIDE:
        raise ValueError(f"{name} is over {MAX_IMAGE_SIDE} pixels on its long side")
    return name


class Uploads:
    """Uploads waiting for a message, per user, in a folder per upload under a folder per day, erased by prefix."""

    def __init__(self, files: FileStore):
        self.files = files
        self.swept: dict[str, date] = {}  # by user

    async def put(self, user: str, name: str, mime_type: str, data: bytes, today: date | None = None) -> str:
        """Stores a checked file and returns its id (ValueError if refused). A day's first upload sweeps stale ones."""
        # A PDF too large or locked for the model is stored as a plain file; the coding agent reads the pages it needs.
        pages = None
        if mime_type == PDF and len(data) > MAX_MEDIA_BYTES:
            mime_type = BINARY
        elif mime_type == PDF and data.startswith(b"%PDF-"):
            pages = await asyncio.to_thread(pages_in, data)
            if not pages:
                mime_type = BINARY
        name = checked(name, mime_type, data)
        today = today or date.today()
        day, upload = today.strftime("%Y%m%d"), uuid.uuid4().hex
        meta = json.dumps({"name": name, "mime_type": mime_type or BINARY, "pages": pages}).encode()
        await self.files.put(upload_key(user, day, upload, "meta.json"), meta)
        await self.files.put(upload_key(user, day, upload, "data"), data)
        await self.sweep(user, today)
        return f"{day}-{upload}"

    async def blocks(self, user: str, ids, opener: bool) -> list[dict]:
        """Content blocks for the uploads a message names, each with a unique `filename` and a text block naming it
        (the model doesn't read block file names). Without an `opener`, an agent that opens files (a code runner or a
        saved computer), files the model can't read are refused. ValueError if an upload is missing or refused."""
        if not isinstance(ids, list) or len(ids) > MAX_FILES or not all(isinstance(each, str) for each in ids):
            raise ValueError(f"attachments must be a list of at most {MAX_FILES} upload ids")
        blocks, names = [], set()
        for each in ids:
            if not (found := UPLOAD_ID.fullmatch(each)):
                raise ValueError(f"no such upload: {each}")
            try:
                meta = json.loads(await self.files.get(upload_key(user, *found.groups(), "meta.json")))
                data = await self.files.get(upload_key(user, *found.groups(), "data"))
            except FileNotFoundError:
                raise ValueError(f"no such upload: {each}") from None
            mime_type = meta["mime_type"]
            name = unique(meta["name"], names)  # checked when uploaded
            readable = mime_type in MEDIA_TYPES
            if mime_type == PDF and not meta.get("pages"):
                raise ValueError(f"{name} has no page count. Upload it again.")
            if not readable and not opener:
                raise ValueError(f"{name} can be opened only by a coding task or on a computer, and there is neither")
            # The name goes first, because a name after a file reads as the next file's name.
            blocks.append({"type": "text", "text": told_of(name, data, readable)})
            blocks.append({
                "type": "image" if mime_type.startswith("image/") and readable else "file",
                "base64": base64.b64encode(data).decode(), "mime_type": mime_type, "filename": name,
                **({"pages": meta["pages"]} if mime_type == PDF else {}),
            })
        return blocks

    async def get(self, user: str, upload_id: str) -> tuple[str, bytes]:
        """An upload's type and bytes, to view before sending. FileNotFoundError if it doesn't exist."""
        if not (found := UPLOAD_ID.fullmatch(upload_id)):
            raise FileNotFoundError(upload_id)
        meta = json.loads(await self.files.get(upload_key(user, *found.groups(), "meta.json")))
        return meta["mime_type"], await self.files.get(upload_key(user, *found.groups(), "data"))

    async def delete(self, user: str, ids) -> None:
        """Erases the uploads a message used; the run keeps its own copies."""
        for each in ids:
            if found := UPLOAD_ID.fullmatch(each):
                await self.files.delete_prefix(upload_key(user, *found.groups()))

    async def sweep(self, user: str, today: date) -> None:
        """Erases the user's day folders from STALE_DAYS to KEPT_DAYS days ago, at most once a day."""
        if self.swept.get(user) == today:
            return
        for days in range(STALE_DAYS, KEPT_DAYS + 1):
            await self.files.delete_prefix(upload_key(user, (today - timedelta(days=days)).strftime("%Y%m%d")))
        self.swept[user] = today


def shortened(name: str) -> str:
    """Cuts the name to MAX_NAME bytes, keeping the extension, so it stays under 255 bytes after unique()."""
    if len(name.encode()) <= MAX_NAME:
        return name
    extension = found[0] if (found := EXTENSION.search(name)) else ""
    stem = name[: len(name) - len(extension)].encode()[: MAX_NAME - len(extension)]
    return stem.decode(errors="ignore").rstrip() + extension


def unique(name: str, taken: set[str]) -> str:
    """Numbers the name if one in `taken` matches it, case aside, as Windows and macOS read names: report.xlsx,
    report (2).xlsx. `taken` holds the names case-folded."""
    stem, dot, extension = name.rpartition(".")
    stem, dot = (stem, dot) if stem else (name, "")
    number, chosen = 1, name
    while chosen.casefold() in taken:
        number += 1
        chosen = f"{stem} ({number}){dot}{extension if dot else ''}"
    taken.add(chosen.casefold())
    return chosen


def told_of(name: str, data: bytes, readable: bool) -> str:
    """The text before a file's block: the name, or for a file the model can't read, that a task can open it, and any
    short text."""
    if readable:
        return f"{name}:"
    text = as_text(data) if len(data) <= MAX_SHOWN else None
    return notes.attached_for_code(name, size(len(data)), text)


def as_text(data: bytes) -> str | None:
    """The file as text if it is UTF-8 without NUL bytes, else None."""
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return None
    return None if "\x00" in text else text


def size(count: int) -> str:
    return f"{count} bytes" if count < 1024 else f"{count / 1024:.0f} KB" if count < 2**20 else f"{count / 2**20:.1f} MB"
