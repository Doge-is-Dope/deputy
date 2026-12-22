"""Code runner contract: the sandbox, apart from the runtime, where the coding agent runs commands and keeps files.
HttpCodeRunner (sandbox.http) reaches the code-runner container; another sandbox would plug in here."""

from dataclasses import dataclass
from typing import Protocol


# Where attachments are staged in a conversation's folder.
ATTACHMENTS_DIR = "attachments"


class CodeRunnerError(RuntimeError):
    """The code runner could not be reached, or failed."""


@dataclass(frozen=True)
class Status:
    connected: bool
    detail: str = ""


@dataclass(frozen=True)
class RunOutput:
    code: int | None  # None when stopped for running too long
    text: str  # stdout and stderr together, the middle cut out when long
    cut: int  # bytes cut


class CodeRunner(Protocol):
    """Each conversation (`thread`) has a working folder its tasks share; each task runs its commands one at a time,
    side by side with the others. Refusals raise ValueError; connection or server failures raise CodeRunnerError and
    end the task. Paths may be relative, or absolute within the folder."""

    async def status(self) -> Status: ...
    async def run(self, thread: str, task: str, script: str, seconds: float) -> RunOutput: ...  # a bash script
    async def write(self, thread: str, path: str, content: str) -> str: ...  # a text file
    async def has(self, thread: str, path: str) -> bool: ...
    async def put(self, thread: str, path: str, data: bytes) -> None: ...  # never replacing a file there
    async def read(self, thread: str, path: str) -> bytes: ...  # FileNotFoundError when missing
    async def stop(self, task: str) -> None: ...  # the running command, if any
    async def delete(self, thread: str) -> None: ...  # the working folder, if any
    async def close(self) -> None: ...
