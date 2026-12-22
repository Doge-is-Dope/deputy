"""Files a computer task gives the user: names checked once before any drop-off, sizes capped, and the file kept on the
code runner under a link the runtime builds."""

import hashlib
import os
import time

import pytest

from computer_use.attachments import checked
from computer_use.dropoff import MAX_BYTES, Attached, NoExchange, NotPlaced, NotTaken, checked_name, fetch
from computer_use.local_desktops import LocalExchange
from computer_use.prompts import notes
from computer_use.prompts.computer import desktop_offline, not_created
from computer_use.sandbox import CodeRunnerError
from computer_use.tools.files import send_file_tool

from conftest import FakeCodeRunner


class Folder:
    """An exchange holding these files; records the names it was asked for."""

    def __init__(self, **files: bytes):
        self.files = files
        self.asked: list[str] = []

    async def place(self, thread, name, load):
        raise AssertionError("not placing")

    async def take(self, thread, name):
        self.asked.append(name)
        if name not in self.files:
            raise NotTaken(f"there is no {name} in the folder")
        return self.files[name]

    async def folder(self, thread):
        return f"/shared/{thread}"


@pytest.mark.parametrize("name", ["報表.xlsx", "a b (2).txt", "x [1]%23#).csv", ".hidden", "a..b", "é" * 127,
                                  "👨\u200d👩\u200d👧 家庭.png", "می\u200cخواهم.pdf"])
def test_a_file_name_is_any_single_name(name):
    assert checked_name(name) == name


@pytest.mark.parametrize("name", [
    "", " ", ".", "..", "../t2/f", "a/b", "link/x", "a\\b", "..\\f", "a\x00b", "a\nb", "a\x7fb", "é" * 128,
    "\u202egnp.exe", "a\u2066b",
])
async def test_a_path_or_a_strange_name_never_reaches_an_exchange(name):
    folder = Folder()
    with pytest.raises(NotTaken, match="not a file name"):
        await fetch(folder, "t1", name)
    assert folder.asked == []
    with pytest.raises(ValueError, match="not a file name"):
        checked_name(name)


async def test_a_file_over_the_cap_is_refused_whatever_the_drop_off_returned():
    with pytest.raises(NotTaken, match="over 32 MB"):
        await fetch(Folder(big=b"x" * (MAX_BYTES + 1)), "t1", "big")
    assert await fetch(Folder(full=b"x" * MAX_BYTES), "t1", "full") == b"x" * MAX_BYTES


async def test_a_sent_file_is_kept_by_its_content_and_linked_once():
    runner, sent = FakeCodeRunner(), {}
    send = send_file_tool(Folder(**{"a #1.txt": b"one"}), runner, "t1", sent)

    assert await send.ainvoke({"name": "a #1.txt"}) == notes.sent("a #1.txt")
    assert await send.ainvoke({"name": "a #1.txt"}) == notes.sent("a #1.txt")

    digest = hashlib.sha256(b"one").hexdigest()[:8]
    assert runner.files == {f"computer/{digest}/a #1.txt": b"one"}
    assert sent == {"a #1.txt": notes.sent_link("a #1.txt", f"sandbox:/workspace/t1/computer/{digest}/a%20%231.txt")}


async def test_a_file_that_cannot_be_sent_says_why_and_links_nothing():
    runner, sent = FakeCodeRunner(), {}
    send = send_file_tool(Folder(ok=b"1"), runner, "t1", sent)

    assert await send.ainvoke({"name": "gone.txt"}) == "Not sent: there is no gone.txt in the folder."
    assert (await send.ainvoke({"name": "../x"})).startswith("Not sent: '../x' is not a file name")

    async def down(*_):
        raise CodeRunnerError("ConnectError: gone")

    runner.put = down
    assert "could not be saved: ConnectError: gone" in await send.ainvoke({"name": "ok"})
    assert sent == {} and runner.files == {}


async def test_the_latest_file_of_a_name_sent_is_the_one_linked():
    folder, runner, sent = Folder(a=b"one"), FakeCodeRunner(), {}
    send = send_file_tool(folder, runner, "t1", sent)
    await send.ainvoke({"name": "a"})
    folder.files["a"] = b"two"
    await send.ainvoke({"name": "a"})
    assert list(sent) == ["a"] and hashlib.sha256(b"two").hexdigest()[:8] in sent["a"]


@pytest.mark.parametrize("name", ["<https:evil.example>", "a](https://evil.example) [b", "*x*_y_`z`", "!\\[i](j)"])
def test_a_name_shows_as_written_in_its_link_and_makes_no_markdown_of_its_own(name):
    line = notes.sent_link(name, "sandbox:/workspace/t1/computer/0a1b2c3d/x")
    caption = line.removeprefix("- [").removesuffix("](sandbox:/workspace/t1/computer/0a1b2c3d/x)")
    assert all(char not in caption.replace("\\" + char, "") for char in "<>[]()*_`!")


async def test_a_computer_files_cannot_reach_refuses_with_its_reason():
    none = NoExchange("why")
    with pytest.raises(NotPlaced, match="why"):
        await none.place("t1", "a", None)
    with pytest.raises(NotTaken, match="why"):
        await none.folder("t1")



KEY = "ab" * 16


@pytest.fixture
def shared(tmp_path, monkeypatch):
    """A desktop's folder of the files volume as the launcher leaves it; the test's user stands for root and for the
    desktop's user."""
    monkeypatch.setattr(LocalExchange, "OWNED_BY", os.getuid())
    monkeypatch.setattr(LocalExchange, "USER", os.getuid())
    monkeypatch.setattr(LocalExchange, "GROUP", os.getgid())
    (tmp_path / KEY).mkdir(mode=0o755)
    return LocalExchange(tmp_path, KEY)


async def loaded(data: bytes):
    return data


async def test_a_local_desktop_gets_a_folder_per_conversation_files_both_ways(shared):
    # Attachments go first, as a task starts: the folder is made for them.
    assert await shared.place("t1", "報表.xlsx", lambda: loaded(b"PK")) == "/home/desktop/Shared/t1/報表.xlsx"
    assert await shared.folder("t1") == "/home/desktop/Shared/t1"
    assert (shared.root / KEY / "t1").is_dir()
    assert await shared.take("t1", "報表.xlsx") == b"PK"
    # One there stays, as the user or an agent may have changed it.
    async def unread():
        raise AssertionError("a file that stays is not read")

    await shared.place("t1", "報表.xlsx", unread)
    assert await shared.take("t1", "報表.xlsx") == b"PK"
    assert sorted(os.listdir(shared.root / KEY / "t1")) == ["報表.xlsx"]  # no temporary file left
    with pytest.raises(NotTaken, match="no 報表.xlsx"):
        await shared.take("t2", "報表.xlsx")


async def test_a_link_the_desktop_made_is_never_followed_at_any_level(shared, tmp_path):
    secret = tmp_path / "secret"
    secret.write_bytes(b"root's")
    folder = shared.root / KEY / "t1"
    await shared.folder("t1")
    (folder / "passwd").symlink_to(secret)
    with pytest.raises(NotTaken, match="not a regular file"):
        await shared.take("t1", "passwd")
    await shared.place("t1", "passwd", lambda: loaded(b"overwritten?"))  # the link stays, nothing written through it
    assert secret.read_bytes() == b"root's"
    (shared.root / KEY / "t2").symlink_to(tmp_path)  # a conversation's folder swapped for a link
    with pytest.raises(NotTaken):
        await shared.take("t2", "secret")
    with pytest.raises(NotPlaced):
        await shared.place("t2", "a.txt", lambda: loaded(b"x"))
    assert not (tmp_path / "a.txt").exists()


async def test_only_regular_files_are_read_and_a_fifo_never_blocks(shared):
    await shared.folder("t1")
    folder = shared.root / KEY / "t1"
    os.mkfifo(folder / "pipe")
    (folder / "inner").mkdir()
    began = time.monotonic()
    for name in ("pipe", "inner"):
        with pytest.raises(NotTaken, match="not a regular file"):
            await shared.take("t1", name)
    assert time.monotonic() - began < 5


async def test_a_file_over_the_cap_is_refused_before_it_is_read(shared):
    await shared.folder("t1")
    with open(shared.root / KEY / "t1" / "big", "wb") as file:
        file.truncate(MAX_BYTES + 1)  # sparse: no disk used
    with pytest.raises(NotTaken, match="over 32 MB"):
        await shared.take("t1", "big")


async def test_without_the_launchers_folder_nothing_moves_and_the_agent_is_told_to_restart(shared, monkeypatch):
    other = LocalExchange(shared.root, "f" * 32)  # never started with a shared folder
    with pytest.raises(NotTaken, match="start it again"):
        await other.folder("t1")
    monkeypatch.setattr(LocalExchange, "OWNED_BY", os.getuid() + 1)  # a folder not the launcher's
    with pytest.raises(NotTaken, match="start it again"):
        await shared.folder("t1")


async def test_a_disk_error_is_said_and_fails_no_task(shared, monkeypatch):
    def full(*args, **kwargs):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(os, "mkdir", full)
    with pytest.raises(NotTaken, match="No space left"):
        await shared.folder("t1")
    with pytest.raises(NotPlaced, match="No space left"):
        await shared.place("t1", "a.txt", lambda: loaded(b"x"))


@pytest.mark.parametrize("thread", ["", "../x", "a/b", ".hidden", "x" * 101])
async def test_a_conversation_folder_is_named_only_as_a_conversation_is(shared, thread):
    with pytest.raises(NotTaken, match="not a conversation"):
        await shared.folder(thread)


def test_a_reason_that_ends_its_own_sentence_gets_no_second_full_stop():
    assert notes.not_sent("There is no a.txt in the folder.") == "Not sent: There is no a.txt in the folder."
    assert notes.no_send("The host did not answer. ") == "Files cannot be sent from this computer to the user: The host did not answer."
    assert notes.not_placed("a.txt", "Refused.") == "- a.txt: not available (Refused)"
    assert not_created("The launcher failed.") == "Not created: The launcher failed."
    assert desktop_offline("It did not answer.") == "the computer is not connected (It did not answer). Nothing was done."


@pytest.mark.parametrize("uploaded", ["👨\u200d👩\u200d👧 家庭.txt", "می\u200cخواهم.txt", "../../etc/passwd", "a\\b\n.txt"])
async def test_an_attachment_goes_under_its_uploaded_name_which_is_never_a_path(shared, uploaded):
    name = checked(uploaded, "text/plain", b"x")
    block = {"type": "file", "base64": "eA==", "mime_type": "text/plain", "filename": name}
    placed, missed = await Attached(None, "t1", [], [block]).place(shared)
    assert missed == [] and placed == [notes.placed_at(name, f"/home/desktop/Shared/t1/{name}")]
    assert os.listdir(shared.root / KEY / "t1") == [name] and "/" not in name
