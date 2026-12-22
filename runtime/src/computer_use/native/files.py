"""Files passed to and from the Windows machine through its host, in one folder per conversation that only the Windows
user can read, for a computer task."""

from computer_use.dropoff import MAX_BYTES, Load, NotPlaced, NotTaken, NotYet
from computer_use.native import HostError
from computer_use.native.lease import Lease
from computer_use.prompts import notes

# A file of up to 32 MiB on a slow link.
FILE_SECONDS = 120
FOLDER_SECONDS = 10


class WindowsExchange:
    """Under the lease the task holds. What the host can do is asked before sending, as an older host drops what it
    does not know."""

    def __init__(self, lease: Lease):
        self.lease = lease

    async def place(self, thread: str, name: str, load: Load) -> str:
        target = self._target("files.put", notes.OLDER_FILE_HOST, NotPlaced)
        try:
            return await self.lease.channel.put_file(target, thread, name, await load(), timeout=FILE_SECONDS)
        except HostError as error:
            raise NotPlaced(str(error)) from None

    async def take(self, thread: str, name: str) -> bytes:
        target = self._target("files.get", notes.OLDER_TAKE_HOST, NotTaken)
        try:
            return await self.lease.channel.get_file(target, thread, name, limit=MAX_BYTES, timeout=FILE_SECONDS)
        except HostError as error:
            raise NotTaken(str(error)) from None

    async def folder(self, thread: str) -> str:
        target = self._target("files.get", notes.OLDER_TAKE_HOST, NotTaken)
        try:
            return await self.lease.channel.make_folder(target, thread, timeout=FOLDER_SECONDS)
        except HostError as error:
            raise NotTaken(str(error)) from None

    def _target(self, capability: str, older: str, refused: type[Exception]) -> dict:
        if self.lease.target is None:  # taken again once the host answers
            raise NotYet(notes.no_lease(self.lease.problem))
        if capability not in self.lease.capabilities:
            raise refused(older)
        return self.lease.target
