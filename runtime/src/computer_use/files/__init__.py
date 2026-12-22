"""Storage for conversations' media (screenshots, thumbnails, attachments) and uploads, apart from the records. Keys
nest by user, conversation (`thread_key`) or upload day, so each group shares a prefix. LocalFileStore (files.local)
keeps them under the data folder; adapters.build_stores makes the one instance."""

from typing import Protocol


class FileStore(Protocol):
    async def put(self, key: str, data: bytes) -> None: ...  # replaces any with the same key

    async def exists(self, key: str) -> bool: ...

    async def get(self, key: str) -> bytes: ...  # FileNotFoundError if missing

    async def delete_prefix(self, prefix: str) -> None: ...  # a folder path ending in "/"; missing is not an error


def run_key(user: str, run: str) -> str:
    """The prefix of an older-format run's files, erased with it."""
    return f"users/{user}/runs/{run}/"


def thread_key(user: str, thread: str, name: str = "") -> str:
    """A conversation's media file key, or its prefix when no name is given."""
    return f"users/{user}/threads/{thread}/{name}"


def upload_key(user: str, day: str, upload: str = "", name: str = "") -> str:
    """An uploaded file's key; without a name the upload's folder, without an upload the day's."""
    return f"users/{user}/uploads/{day}/" + (f"{upload}/{name}" if upload else "")
