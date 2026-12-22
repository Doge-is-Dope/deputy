"""Commands and browser tools on Windows through the Windows Tools host: the transport, the lease and what the
model is told."""

import asyncio
import hashlib
import json
from types import SimpleNamespace

import pytest
from langchain_core.messages import AIMessage

from computer_use.adapters import build_desktops
from computer_use.storage.desktops import Secrets
from computer_use.computers import Status
from computer_use.config import RunChoices
from computer_use.native import HostError
from computer_use.desktop.screen import capture
from computer_use.native.execution import MAX_OUTPUT_CHARACTERS, PROGRAM_SECONDS, Commands, page_report, report
from computer_use.native import lease as leases
from computer_use.native import mcp
from computer_use.native.lease import Lease
from computer_use.native.mcp import CLIENT, Connection, McpChannel, check_certificate, mcp_headers
from computer_use.prompts.computer import BROWSER
from computer_use.tools.native import browser_tools, command_tools

from conftest import approval_file
from computer_use.prompts import notes
from conftest import (
    FakeCodeRunner, attachment, computer_use_result, desktop_ended, handing_files, logged, notes_so_far, run_turn, tool_call,
    use_script,
)

TARGET = {"environmentGeneration": "g", "hostInstance": "h", "sessionId": 1, "controlEpoch": 1}
RAN = {"state": "succeeded", "exitCode": 0, "error": None, "durationMs": 340, "output": "22\r\n", "outputTruncated": False}
PAGE = {"content": [{"type": "text", "text": "Successfully clicked on the element"}]}
FORM = {"type": "object", "properties": {"pageId": {"type": "number"}, "uid": {"type": "string"},
        "includeSnapshot": {"type": "boolean"}, "filePath": {"type": "string"}}, "required": ["pageId", "uid"]}
LISTED = [
    {"name": "windows_exec_run", "inputSchema": {"type": "object"}},
    {"name": "browser_click", "description": "Clicks on the provided element", "inputSchema": FORM},
    {"name": "browser_take_snapshot", "description": "Take a text snapshot", "inputSchema": FORM},
    {"name": "browser_take_screenshot", "description": "Take a screenshot", "inputSchema": FORM},
]


class Host:
    """A host that answers calls as the real one does, and remembers them."""

    def __init__(self):
        self.calls: list[tuple[str, dict | None, dict | None]] = []
        self.fail: HostError | None = None
        self.result = RAN
        self.listed = LISTED[:1]
        self.capabilities = ["describe", "control.resume", "control.heartbeat", "control.takeover", "exec.run", "files.put"]
        self.files: dict[str, bytes] = {}  # in the conversation's folder, by name

    async def call(self, method, target=None, args=None, *, timeout=5):
        self.calls.append((method, target, args))
        if self.fail:
            raise self.fail
        if method == "exec.run":
            return self.result
        return {"target": TARGET, "controlOwner": "human" if method == "control.takeover" else "agent",
                "capabilities": self.capabilities}

    async def call_tool(self, name, target, args, *, timeout):
        self.calls.append((name, target, args))
        if self.fail:
            raise self.fail
        return PAGE

    async def tools(self, *, timeout=5):
        self.calls.append(("tools/list", None, None))
        if self.fail:
            raise self.fail
        return self.listed

    async def put_file(self, target, folder, name, data, *, timeout):
        self.calls.append(("files.put", target, {"folder": folder, "name": name, "data": data}))
        if self.fail:
            raise self.fail
        return f"%LOCALAPPDATA%\\WindowsTools\\files\\{folder}\\{name}"

    async def get_file(self, target, folder, name, *, limit, timeout):
        self.calls.append(("files.get", target, {"folder": folder, "name": name}))
        if name not in self.files:
            raise HostError("not_found", f"There is no {name} in the folder.")
        return self.files[name][:limit + 1]

    async def make_folder(self, target, folder, *, timeout):
        self.calls.append(("files.folder", target, {"folder": folder}))
        return f"%LOCALAPPDATA%\\WindowsTools\\files\\{folder}"

    def sent(self) -> list[str]:
        return [method for method, _, _ in self.calls]


TOKEN, FINGERPRINT = "ab" * 32, hashlib.sha256(b"the host's certificate").hexdigest()
URL = f"https://{TOKEN}@127.0.0.1:8767/{FINGERPRINT.upper()}"


def test_one_url_says_where_the_host_is_its_token_and_its_certificate():
    assert Connection.from_url(URL) == Connection("127.0.0.1", 8767, TOKEN, FINGERPRINT)
    assert Connection.from_url(f"https://{TOKEN}@windows.example/{FINGERPRINT}").port == 8767
    for wrong in (f"https://127.0.0.1/{FINGERPRINT}", f"https://{TOKEN}@127.0.0.1", f"http://{TOKEN}@127.0.0.1/{FINGERPRINT}"):
        with pytest.raises(ValueError, match="Windows Tools URL"):
            Connection.from_url(wrong)


def test_only_the_certificate_the_url_names_is_trusted():
    connection = Connection.from_url(URL)
    check_certificate(connection, b"the host's certificate")
    with pytest.raises(HostError) as refused:
        check_certificate(connection, b"another certificate")
    assert refused.value.code == "certificate_changed" and not refused.value.sent


def test_a_desktop_has_windows_tools_only_with_a_url_and_they_write_nothing(settings, control):
    tools = build_desktops(settings, None).build_tools
    assert tools(Secrets("", URL), control) is not None
    assert tools(Secrets("", ""), control) is None
    assert not list(settings.data_dir.glob("windows-tools*"))


async def test_a_tool_call_names_the_session_it_is_for_and_the_lease_goes_beside_mcp():
    posted = []

    def post(path, body, timeout):
        posted.append((path, body))
        if path == "/connector/control":
            return {"id": body["id"], "result": {"target": TARGET}, "error": None}
        return {"id": body["id"], "result": {"structuredContent": {"id": "x", "result": RAN, "error": None}}}

    channel = McpChannel(post)
    assert await channel.call("control.resume", TARGET) == {"target": TARGET}
    assert await channel.call("exec.run", TARGET, {"command": "hostname"}) == RAN
    await channel.call("exec.run", TARGET, {"command": "hostname"})
    paths = [path for path, _ in posted]
    assert paths == ["/connector/control", "/mcp", "/mcp"]  # no handshake: each call stands alone
    control, call, _ = (body for _, body in posted)
    assert control["method"] == "control.resume" and control["target"] == TARGET and control["args"] == {}
    assert call["params"] == {
        "name": "windows_exec_run", "arguments": {"command": "hostname"},
        "_meta": {**CLIENT, "windows-tools/target": TARGET},
    }
    assert CLIENT["io.modelcontextprotocol/protocolVersion"] == "2026-07-28"
    assert mcp_headers(call) == {"Mcp-Method": "tools/call", "Mcp-Name": "windows_exec_run"}
    assert mcp_headers({"method": "tools/list", "params": {}}) == {"Mcp-Method": "tools/list"}


async def test_a_refusal_says_whether_the_call_could_have_run():
    def post(path, body, timeout):
        if body.get("method") != "tools/call":
            return {"id": body.get("id"), "result": {}}
        return {"id": body["id"], "result": {"structuredContent": {"id": "x", "result": None, "error": error}}}

    channel = McpChannel(post)
    error = {"code": "control_required", "message": "Acquire the lease.", "delivery": "not_sent"}
    with pytest.raises(HostError) as refused:
        await channel.call("exec.run", TARGET, {"command": "x"})
    assert refused.value.code == "control_required" and not refused.value.sent
    error = {"code": "internal_error", "message": "Unknown.", "delivery": "unknown"}
    with pytest.raises(HostError) as unknown:
        await channel.call("exec.run", TARGET, {"command": "x"})
    assert unknown.value.sent


async def test_a_request_the_host_refuses_before_reading_it_ran_nothing():
    answer = {}

    def post(path, body, timeout):
        return {"id": body["id"], **answer}

    channel = McpChannel(post)
    answer = {"error": {"code": -32602, "message": "unknown tool"}}  # refused before any tool ran
    with pytest.raises(HostError) as refused:
        await channel.call("exec.run", TARGET, {"command": "x"})
    assert not refused.value.sent and "unknown tool" in str(refused.value)
    answer = {"error": {"code": -32603, "message": "internal"}}  # could have run
    with pytest.raises(HostError) as unknown:
        await channel.call("exec.run", TARGET, {"command": "x"})
    assert unknown.value.sent


async def test_listing_tools_never_counts_as_having_run_something():
    def post(path, body, timeout):
        raise HostError("no_reply", "The host did not reply.")

    with pytest.raises(HostError) as failed:
        await McpChannel(post).tools()
    assert not failed.value.sent


async def test_the_lease_is_held_while_the_agent_has_the_desktop_and_only_then(control):
    host = Host()
    lease = Lease(host, control)
    control.write("user", "took over")
    await lease.step()
    assert host.calls == [] and lease.target is None and "user has control" in lease.problem

    control.write("agent", "returned")
    await lease.step()
    await lease.step()
    assert host.sent() == ["describe", "control.resume", "control.heartbeat"] and lease.target == TARGET

    control.write("user", "took over")
    await lease.step()
    assert host.sent()[-1] == "control.takeover" and lease.target is None


async def test_a_fault_keeps_who_has_the_desktop_and_the_lease_is_taken_again(control):
    host = Host()
    lease = Lease(host, control)
    control.write("agent", "returned")
    before = control.read()
    await lease.step()
    host.fail = HostError("unreachable", "The host did not answer.", sent=False)
    await lease.step()
    assert lease.target is None and lease.problem == "The host did not answer." and control.read() == before
    host.fail = None
    await lease.step()
    assert lease.target == TARGET and lease.problem == "" and control.read() == before
    await lease.close()
    assert host.sent()[-1] == "control.takeover"


async def test_the_status_says_whether_the_host_answers_checked_again_after_a_while(control, monkeypatch):
    host = Host()
    lease = Lease(host, control)
    host.fail = HostError("unreachable", "The host did not answer.", sent=False)
    assert await lease.status() == Status(False, "The host did not answer.")
    host.fail = None
    assert not (await lease.status()).connected and host.sent() == ["describe"]  # the last check holds a while
    monkeypatch.setattr(leases, "STATUS_SECONDS", 0)
    assert await lease.status() == Status(True)
    control.write("agent", "returned")
    await lease.step()
    host.calls.clear()
    assert await lease.status() == Status(True) and not host.calls  # a lease held says so itself


async def test_status_reads_asked_for_at_once_share_one_describe(control):
    # A host that takes seconds to answer, or never does, while the page asks every 1.5 s.
    host, answer = Host(), asyncio.Event()
    call = host.call

    async def slow(method, *args, **kwargs):
        await answer.wait()
        return await call(method, *args, **kwargs)

    host.call = slow
    lease = Lease(host, control)
    asked = [asyncio.create_task(lease.status()) for _ in range(3)]
    await asyncio.sleep(0)
    asked[0].cancel()  # a page that goes away does not stop the read the others wait for
    answer.set()
    assert await asyncio.wait_for(asyncio.gather(*asked[1:]), 1) == [Status(True)] * 2
    assert host.sent() == ["describe"]


def commands(host, control, executor) -> tuple[Commands, Lease]:
    lease = Lease(host, control)
    return Commands(lease, executor), lease


async def test_a_command_returns_how_it_ended_what_it_printed_and_the_screen(executor, control):
    host = Host()
    run, lease = commands(host, control, executor)
    await lease.step()
    result = await run.run("(Get-Content a.txt | Select-String example).Count", 30)
    assert result.ok and result.text.startswith("Exit code 0 after 0.3 s.\n22\n") and result.frame is not None
    assert host.calls[-1] == ("exec.run", TARGET, {"command": "(Get-Content a.txt | Select-String example).Count", "timeoutMs": 30000})


async def test_no_command_is_sent_without_the_lease_or_while_the_user_has_the_desktop(executor, control):
    host = Host()
    run, lease = commands(host, control, executor)
    waiting = await run.run("hostname", 30)
    assert not waiting.ok and "unavailable right now (not started yet)" in waiting.text
    await lease.step()
    control.write("user", "took over")
    held = await run.run("hostname", 30)
    assert not held.ok and "the user has control" in held.text
    assert "exec.run" not in host.sent()


async def test_a_lost_reply_is_told_as_unknown_and_a_refusal_as_not_executed(executor, control):
    host = Host()
    run, lease = commands(host, control, executor)
    await lease.step()
    host.fail = HostError("no_reply", "The host did not reply.")
    unknown = await run.run("Remove-Item a.txt", 30)
    assert unknown.ok and unknown.text.startswith("Outcome unknown: the command may have run") and unknown.frame is not None
    host.fail = HostError("desktop_busy", "An exec job owns this session.", sent=False)
    refused = await run.run("Remove-Item a.txt", 30)
    assert not refused.ok and refused.text == "Not executed: An exec job owns this session."
    assert host.sent().count("exec.run") == 2  # neither was sent again


async def test_an_approval_covers_one_command(executor, control):
    host = Host()
    run, lease = commands(host, control, executor)
    await lease.step()
    executor.approve_next()
    await run.run("hostname", 30)
    assert not executor.approved


def test_a_report_says_how_the_command_ended():
    assert report(RAN) == "Exit code 0 after 0.3 s.\n22"
    assert report(RAN | {"output": ""}) == "Exit code 0 after 0.3 s.\n(no output)"
    assert report(RAN | {"state": "failed", "exitCode": 7}).startswith("Exit code 7 after")
    assert report(RAN | {"state": "timed_out", "exitCode": 1, "durationMs": 30012}).startswith(
        "Stopped after 30.0 s: the command did not finish in time.")
    assert report(RAN | {"state": "cancelled", "exitCode": 1}).startswith("Stopped after 0.3 s: the desktop changed hands.")
    assert report(RAN | {"state": "failed", "exitCode": None, "error": "no such program"}).startswith(
        "The command could not be started: no such program")
    long = report(RAN | {"output": "x" * (MAX_OUTPUT_CHARACTERS + 5) + "end"})
    assert "Only the end of its output is shown." in long and long.endswith("end")
    assert len(long.split("\n", 1)[1]) == MAX_OUTPUT_CHARACTERS


def test_a_command_can_be_held_for_approval_like_other_input(executor, control):
    [tool] = command_tools(commands(Host(), control, executor)[0])
    schema = tool.tool_call_schema.model_json_schema()
    assert tool.name == "run_command" and "needs_confirmation" in schema["required"] and "consequence" in schema["properties"]
    assert schema["properties"]["timeout"]["maximum"] == 600 and schema["properties"]["command"]["maxLength"] == 32000


async def test_a_task_has_commands_unless_the_user_turned_them_off(settings, computer, control, monkeypatch):
    host = Host()
    windows = Lease(host, control)

    async def offered(**choices) -> set[str]:
        model, _ = use_script(monkeypatch, [AIMessage(content="Done.")])
        await run_turn(settings, "tidy the folder", max_steps=5, computer=computer, windows=windows, **choices)
        return {tool.name for tool in model.bindings[0]["tools"]}

    assert "run_command" in await offered()
    assert host.sent() == ["describe", "control.resume", "tools/list", "control.takeover"]
    host.calls.clear()
    assert "run_command" not in await offered(choices=RunChoices(commands=False))
    assert not host.calls


async def test_a_computer_task_gets_on_its_computer_the_attached_files_the_main_agent_names(
    settings, computer, control, monkeypatch
):
    host = Host()
    handing = handing_files("報表.xlsx")
    computer_model, main_model = use_script(monkeypatch, [AIMessage("Filled.")], main=[handing, AIMessage("Done.")])
    media = [attachment("報表.xlsx", b"PK sheet"), attachment("notes.txt", b"notes")]

    await run_turn(settings, "fill it", max_steps=5, computer=computer, windows=Lease(host, control), media=media)

    start_task = next(tool for tool in main_model.bindings[0]["tools"] if tool.name == "start_task")
    files = start_task.tool_call_schema.model_json_schema()["properties"]["files"]
    assert files["anyOf"][0]["items"]["enum"] == ["報表.xlsx", "notes.txt"]
    [(_, target, placed)] = [call for call in host.calls if call[0] == "files.put"]  # only the file it named
    assert (placed["name"], placed["data"], target) == ("報表.xlsx", b"PK sheet", TARGET)
    opening = str(computer_model.received[0])
    assert "WindowsTools\\\\files" in opening and "報表.xlsx" in opening and "notes.txt" not in opening


async def test_an_older_host_is_sent_no_file_and_the_task_is_told_to_update_it(settings, computer, control, monkeypatch):
    host = Host()
    host.capabilities.remove("files.put")
    handing = handing_files("報表.xlsx")
    computer_model, _ = use_script(monkeypatch, [AIMessage("Filled.")], main=[handing, AIMessage("Done.")])

    await run_turn(settings, "fill it", max_steps=5, computer=computer, windows=Lease(host, control),
                   media=[attachment("報表.xlsx", b"PK")])

    assert "files.put" not in host.sent()
    assert notes.not_placed("報表.xlsx", notes.OLDER_FILE_HOST) in str(computer_model.received[0])


async def test_a_computer_without_windows_tools_is_told_why_the_files_are_not_there(settings, computer, monkeypatch):
    handing = handing_files("報表.xlsx")
    computer_model, _ = use_script(monkeypatch, [AIMessage("Filled.")], main=[handing, AIMessage("Done.")])

    await run_turn(settings, "fill it", max_steps=5, computer=computer, media=[attachment("報表.xlsx", b"PK")])

    assert notes.not_placed("報表.xlsx", notes.NO_FILE_HOST) in str(computer_model.received[0])


async def test_a_file_goes_to_the_host_beside_mcp():
    sent = []

    def send(method, path, body, headers, timeout, limit):
        sent.append((method, path, body))
        return 200, json.dumps({"id": "x", "result": {"path": "C:\\f\\a.txt", "written": True}, "error": None}).encode()

    assert await McpChannel(lambda *args: {}, send).put_file(TARGET, "t1", "報 a.txt", b"bytes", timeout=5) == "C:\\f\\a.txt"
    [(method, path, body)] = sent
    assert (method, body) == ("PUT", b"bytes")
    assert path.startswith("/connector/files?") and "name=%E5%A0%B1+a.txt" in path and "controlEpoch=1" in path


async def test_a_file_comes_back_from_the_host_read_no_further_than_the_cap():
    sent = []
    answers = iter([(200, b"PK sheet"), (422, json.dumps({"id": "x", "result": None, "error": {
        "code": "not_found", "message": "There is no b.txt in the folder."}}).encode()), (500, b"<html>")])

    def send(method, path, body, headers, timeout, limit):
        sent.append((method, path, limit))
        return next(answers)

    channel = McpChannel(lambda *args: {}, send)
    assert await channel.get_file(TARGET, "t1", "報表.xlsx", limit=10, timeout=5) == b"PK sheet"
    with pytest.raises(HostError) as refused:
        await channel.get_file(TARGET, "t1", "b.txt", limit=10, timeout=5)
    assert refused.value.code == "not_found"
    with pytest.raises(HostError, match="HTTP 500"):
        await channel.get_file(TARGET, "t1", "b.txt", limit=10, timeout=5)
    method, path, limit = sent[0]
    assert (method, limit) == ("GET", 11) and "name=%E5%A0%B1%E8%A1%A8.xlsx" in path and "controlEpoch=1" in path


class Reply:
    """An HTTP response whose body may end before the length it states, as when the connection drops."""

    def __init__(self, body: bytes, length: int | None):
        self.status, self.body, self.length = 200, body, length

    def read(self, amount=None):
        data, self.body = (self.body, b"") if amount is None else (self.body[:amount], self.body[amount:])
        if self.length is not None:
            self.length -= len(data)
        return data


def replying(monkeypatch, reply: Reply):
    """The transport's send, against a host that gives `reply`; no socket is opened."""
    class Opened:
        def __init__(self, *args, **kwargs):
            self.sock = SimpleNamespace(getpeercert=lambda binary_form: b"the host's certificate")

        def connect(self):
            pass

        def request(self, *args):
            pass

        def getresponse(self):
            return reply

        def close(self):
            pass

    monkeypatch.setattr(mcp.http.client, "HTTPSConnection", Opened)
    return mcp.https(Connection.from_url(URL))[1]


def test_a_file_cut_off_on_the_way_is_never_taken_as_whole(monkeypatch):
    with pytest.raises(HostError) as cut:
        replying(monkeypatch, Reply(b"PK sh", 8))("GET", "/connector/files", b"", {}, 5, 100)
    assert cut.value.code == "no_reply"
    assert replying(monkeypatch, Reply(b"PK sheet", 8))("GET", "/connector/files", b"", {}, 5, 100) == (200, b"PK sheet")
    # A longer file is read only up to the limit, so its size shows without reading it whole.
    assert replying(monkeypatch, Reply(b"x" * 50, 50))("GET", "/connector/files", b"", {}, 5, 11) == (200, b"x" * 11)


@pytest.mark.parametrize("body", [b"[" * 50_000, b"[" * 200_000, b"\xff", b"[]", json.dumps({"error": "x"}).encode()])
async def test_a_strange_refusal_is_reported_by_its_status(body):
    channel = McpChannel(lambda *args: {}, lambda *args: (422, body))
    with pytest.raises(HostError, match="HTTP 422"):
        await channel.get_file(TARGET, "t1", "a.txt", limit=10, timeout=5)
    with pytest.raises(HostError, match="HTTP 422"):
        await channel.make_folder(TARGET, "t1", timeout=5)


async def test_a_put_without_a_name_makes_the_conversations_folder():
    sent = []

    def send(method, path, body, headers, timeout, limit):
        sent.append((method, path, body))
        return 200, json.dumps({"id": "x", "result": {"path": "C:\\f\\t1"}, "error": None}).encode()

    assert await McpChannel(lambda *args: {}, send).make_folder(TARGET, "t1", timeout=5) == "C:\\f\\t1"
    [(method, path, body)] = sent
    assert (method, body) == ("PUT", b"") and "folder=t1" in path and "name=" not in path


def sending(name: str) -> list[AIMessage]:
    """A computer task that sends a file, then replies."""
    call = {"id": "c1", "name": "send_file", "args": {"name": name}, "type": "tool_call"}
    return [AIMessage(content="", tool_calls=[call]), AIMessage("Sent it.")]


async def test_a_computer_task_sends_the_user_a_file_and_the_main_agent_gets_its_link(
    settings, computer, control, monkeypatch
):
    host = Host()
    host.capabilities.append("files.get")
    host.files["報表 [v2].xlsx"] = b"PK sheet"
    runner = FakeCodeRunner()
    computer_model, main_model = use_script(monkeypatch, sending("報表 [v2].xlsx"))

    await run_turn(settings, "make the sheet and give it to me", max_steps=5, computer=computer,
                   windows=Lease(host, control), code_runner=runner)

    folder = "%LOCALAPPDATA%\\WindowsTools\\files\\"
    assert notes.send_folder(folder + main_model_thread(host)) in texts(computer_model.received[0])
    digest = hashlib.sha256(b"PK sheet").hexdigest()[:8]
    assert runner.files == {f"computer/{digest}/報表 [v2].xlsx": b"PK sheet"}
    link = f"sandbox:/workspace/{main_model_thread(host)}/computer/{digest}/%E5%A0%B1%E8%A1%A8%20%5Bv2%5D.xlsx"
    assert notes.sent_link("報表 [v2].xlsx", link) in texts(main_model.received[-1])


def texts(messages) -> str:
    """What the messages say, unescaped."""
    return "\n".join(block if isinstance(block, str) else block.get("text", "") for message in messages
                     for block in (message.content if isinstance(message.content, list) else [message.content]))


def main_model_thread(host: Host) -> str:
    """The conversation the host made a folder for."""
    return next(args["folder"] for method, _, args in host.calls if method == "files.folder")


async def test_a_task_started_while_the_user_has_the_desktop_gets_its_files_once_control_returns(
    settings, computer, control, monkeypatch, fast_polls
):
    host = Host()
    host.capabilities.append("files.get")
    model, _ = use_script(monkeypatch, [AIMessage("Filled.")], main=[handing_files("a.txt"), AIMessage("Done.")])
    control.write("user", "editing a slide")
    turn = asyncio.create_task(run_turn(settings, "fill it", max_steps=5, computer=computer, code_runner=FakeCodeRunner(),
                                        windows=Lease(host, control), media=[attachment("a.txt", b"x")]))
    async with asyncio.timeout(10):
        while not any("The user has control" in text for text in notes_so_far(settings)):
            await asyncio.sleep(0.01)
        assert host.sent() == [] and model.received == []  # nothing is touched meanwhile
        control.write("agent", "returned by user")
        result = await turn

    assert "files.put" in host.sent() and "send_file" in {tool.name for tool in model.bindings[0]["tools"]}
    assert "not available" not in texts(model.received[0])
    codes = [note["code"] for note in logged(result, "note")]
    assert (codes.count("userControl"), codes.count("controlReturned")) == (1, 1)
    assert str(model.received[0]).count("'image/png'") == 1  # one screen, taken after the wait


NO_ANSWER = HostError("unreachable", "The Windows Tools host did not answer.", sent=False)


async def test_a_host_that_answers_only_after_the_task_started_gets_its_files_then(
    settings, computer, control, monkeypatch
):
    """As when Windows has just signed in: the host starts some seconds after the desktop shows."""
    monkeypatch.setattr(leases, "BEAT_SECONDS", 0.01)
    host = Host()
    host.capabilities.append("files.get")
    host.fail, host.files["b.txt"] = NO_ANSWER, b"made"
    lease, press = Lease(host, control), computer.press

    async def press_as_the_host_starts(combos):
        host.fail = None
        async with asyncio.timeout(10):
            while lease.target is None:
                await asyncio.sleep(0.01)
        await press(combos)

    monkeypatch.setattr(computer, "press", press_as_the_host_starts)
    runner = FakeCodeRunner()
    model, main = use_script(monkeypatch, [
        AIMessage(content="", tool_calls=[tool_call("c1", "key", text="ctrl+s")]), *sending("b.txt"),
    ], main=[handing_files("a.txt"), AIMessage("Done.")])

    await run_turn(settings, "fill it", max_steps=6, computer=computer, windows=lease, code_runner=runner,
                   media=[attachment("a.txt", b"x")])

    first, second, third = (texts(each) for each in model.received)
    later = notes.files_later(notes.no_lease(str(NO_ANSWER)), ["a.txt"])
    assert later in first and "To give the user a file" not in first
    assert "To give the user a file, save it in" in second and "- a.txt: %LOCALAPPDATA%" in second
    assert third.count("To give the user a file") == 1 and host.sent().count("files.put") == 1  # told and put once
    assert b"made" in runner.files.values() and "/b.txt)" in texts(main.received[-1])


async def test_attached_files_a_lost_lease_kept_back_are_put_once_it_is_held_again(
    settings, computer, control, monkeypatch
):
    monkeypatch.setattr(leases, "BEAT_SECONDS", 0.01)
    host = Host()
    host.capabilities.append("files.get")
    lease, press, made = Lease(host, control), computer.press, host.make_folder

    async def lost_after_the_folder(target, folder, *, timeout):
        host.make_folder = made
        host.fail, lease.target, lease.problem = NO_ANSWER, None, str(NO_ANSWER)
        return await made(target, folder, timeout=timeout)

    async def press_as_the_host_answers(combos):
        host.fail = None
        async with asyncio.timeout(10):
            while lease.target is None:
                await asyncio.sleep(0.01)
        await press(combos)

    host.make_folder = lost_after_the_folder
    monkeypatch.setattr(computer, "press", press_as_the_host_answers)
    model, _ = use_script(monkeypatch, [
        AIMessage(content="", tool_calls=[tool_call("c1", "key", text="ctrl+s")]), AIMessage("Filled."),
    ], main=[handing_files("a.txt", "c.txt"), AIMessage("Done.")])

    await run_turn(settings, "fill it", max_steps=5, computer=computer, windows=lease, code_runner=FakeCodeRunner(),
                   media=[attachment("a.txt", b"x"), attachment("c.txt", b"y")])

    second = texts(model.received[1])
    assert "- a.txt: %LOCALAPPDATA%" in second and "- c.txt: %LOCALAPPDATA%" in second and "not available" not in second


async def test_a_host_that_never_answers_holds_up_nothing(settings, computer, control, monkeypatch):
    host = Host()
    host.fail = NO_ANSWER
    model, _ = use_script(monkeypatch, [*sending("b.txt")], main=[handing_files("a.txt"), AIMessage("Done.")])

    async with asyncio.timeout(10):
        await run_turn(settings, "fill it", max_steps=5, computer=computer, windows=Lease(host, control),
                       code_runner=FakeCodeRunner(), media=[attachment("a.txt", b"x")])

    second = texts(model.received[1])
    assert second.count("yet: Windows Tools is unavailable right now") == 1  # told once, in the opening
    assert "Not sent: Windows Tools is unavailable right now (The Windows Tools host did not answer)." in second
    assert not {"files.put", "files.folder"} & set(host.sent())


async def test_a_desktop_gone_as_a_windows_task_starts_ends_it_before_its_host_is_asked(
    settings, computer, control, monkeypatch, fast_polls
):
    monkeypatch.setattr("computer_use.desktop.executor.RECONNECT_LIMIT_SECONDS", 0.05)
    host = Host()
    model, _ = use_script(monkeypatch, [AIMessage("never asked")])
    status, asked = computer.status, []

    async def dropping():  # connected as the task is handed over, gone once it starts
        computer.connected = not asked
        asked.append(True)
        return await status()

    monkeypatch.setattr(computer, "status", dropping)
    async with asyncio.timeout(10):
        result = await run_turn(settings, "fill it", max_steps=5, computer=computer, windows=Lease(host, control))

    assert desktop_ended(result) == "disconnected" and model.received == [] and host.sent() == []
    assert "the desktop did not reconnect in time" in computer_use_result(result)["result"]


async def test_without_a_way_to_send_files_the_task_is_told_why_and_has_no_send_file(
    settings, computer, control, monkeypatch
):
    async def told(windows, runner, **choices) -> tuple[str, set[str]]:
        model, _ = use_script(monkeypatch, [AIMessage("Done.")])
        await run_turn(settings, "give me the sheet", max_steps=5, computer=computer, windows=windows,
                       code_runner=runner, **choices)
        return texts(model.received[0]), {tool.name for tool in model.bindings[0]["tools"]}

    newer = Host()
    newer.capabilities.append("files.get")
    for windows, runner, choices, why in (
        (Lease(Host(), control), FakeCodeRunner(), {}, notes.OLDER_TAKE_HOST),  # no files.get
        (None, FakeCodeRunner(), {}, notes.NO_FILE_HOST),
        (Lease(newer, control), FakeCodeRunner(), {"choices": RunChoices(commands=False)}, notes.FILES_NEED_COMMANDS),
        (Lease(newer, control), None, {}, notes.NO_RUNNER),
    ):
        opening, tools = await told(windows, runner, **choices)
        assert notes.no_send(why) in opening and "send_file" not in tools


def test_a_channel_lists_the_hosts_tools_and_calls_one_by_its_name():
    posted = []

    def post(path, body, timeout):
        posted.append(body)
        if body["method"] == "tools/list":
            return {"id": body["id"], "result": {"tools": LISTED}}
        if body["method"] == "tools/call":
            return {"id": body["id"], "result": {"structuredContent": {"id": "x", "result": PAGE, "error": None}}}
        return {"id": body.get("id"), "result": {}}

    async def both():
        channel = McpChannel(post)
        return await channel.tools(), await channel.call_tool("browser_click", TARGET, {"uid": "1_2"}, timeout=5)

    assert asyncio.run(both()) == (LISTED, PAGE)
    assert posted[0]["params"] == {"_meta": CLIENT}
    assert posted[-1]["params"] == {
        "name": "browser_click", "arguments": {"uid": "1_2"}, "_meta": {**CLIENT, "windows-tools/target": TARGET},
    }


def test_only_the_offered_browser_tools_are_given_and_those_that_act_ask_like_other_input(executor, control):
    tools = {tool.name: tool.tool_call_schema for tool in browser_tools(LISTED, commands(Host(), control, executor)[0])}
    assert set(tools) == {"browser_click", "browser_take_snapshot"}
    click, snapshot = tools["browser_click"], tools["browser_take_snapshot"]
    assert "needs_confirmation" in click["required"] and "consequence" in click["properties"]
    assert "needs_confirmation" not in snapshot["properties"]
    assert "filePath" not in click["properties"] and click["required"] == ["pageId", "uid", "needs_confirmation"]


async def test_a_browser_call_goes_to_the_host_without_the_flags_and_says_what_the_page_did(executor, control):
    host = Host()
    run, lease = commands(host, control, executor)
    [click, _] = browser_tools(LISTED, run)
    await lease.step()
    args = {"pageId": 1, "uid": "1_2", "includeSnapshot": None, "needs_confirmation": False, "consequence": None}
    runtime = SimpleNamespace(tool_call_id="c1")  # what the agent's tool node passes
    message = await click.coroutine(runtime, **args)
    assert host.calls[-1] == ("browser_click", TARGET, {"pageId": 1, "uid": "1_2"})
    # The text alone: the screen comes once before the next model call.
    assert message.status == "success" and message.content == "Successfully clicked on the element"
    assert executor.unshown
    host.fail = HostError("cancelled", "Stopped: the desktop changed hands.")
    lost = await click.coroutine(runtime, **args)
    assert "Outcome unknown" in lost.content and "its pages are gone" in lost.content
    bad = await click.coroutine(runtime, pageId=1, uid="1")
    assert bad.status == "error" and bad.content.startswith("Not executed") and len(host.calls) == 4


def test_a_page_report_keeps_the_start_and_says_when_a_call_failed():
    assert page_report(PAGE) == "Successfully clicked on the element"
    assert page_report({"content": [], "isError": True}).startswith("The browser call failed.")
    long = page_report({"content": [{"type": "text", "text": "start" + "x" * MAX_OUTPUT_CHARACTERS}]})
    assert long.startswith("start") and long.endswith("(Only the start is shown.)")


async def test_a_browser_step_that_commits_waits_for_the_users_approval(settings, computer, control, monkeypatch):
    host = Host()
    host.listed = LISTED
    windows = Lease(host, control)
    args = {"pageId": 1, "uid": "2_27", "needs_confirmation": True, "consequence": "送出訂單"}
    call = AIMessage(content="", tool_calls=[{"id": "c1", "name": "browser_click", "args": args, "type": "tool_call"}])
    model, _ = use_script(monkeypatch, [call, AIMessage(content="Submitted.")])
    approvals = approval_file(settings)

    async def approve():
        while (pending := approvals.read()) is None:
            await asyncio.sleep(0.01)
        assert "browser_click" not in host.sent()
        approvals.decide(pending.id, "approve", "", "web")

    user = asyncio.create_task(approve())
    await asyncio.wait_for(run_turn(settings, "submit the order", max_steps=5, computer=computer, windows=windows), 20)
    await user
    assert ("browser_click", TARGET, {"pageId": 1, "uid": "2_27"}) in host.calls
    assert BROWSER in model.received[0][0].text


async def test_browser_calls_of_one_reply_run_in_order_stop_at_a_failure_and_the_screen_follows_once(
    settings, computer, control, monkeypatch,
):
    host = Host()
    host.listed = LISTED
    failed = {"content": [{"type": "text", "text": "No such element"}], "isError": True}

    async def call_tool(name, target, args, *, timeout):
        host.calls.append((name, target, args))
        return failed if args["uid"] == "bad" else PAGE

    host.call_tool = call_tool
    clicks = [
        {"id": f"c{n}", "name": "browser_click", "type": "tool_call",
         "args": {"pageId": 1, "uid": uid, "needs_confirmation": False}}
        for n, uid in enumerate(("1_2", "bad", "1_3"))
    ]
    model, _ = use_script(monkeypatch, [AIMessage(content="", tool_calls=clicks), AIMessage(content="Done.")])
    await asyncio.wait_for(run_turn(settings, "click", max_steps=5, computer=computer, windows=Lease(host, control)), 20)
    assert [args["uid"] for name, _, args in host.calls if name == "browser_click"] == ["1_2", "bad"]
    second = model.received[1]
    assert sum("after the browser calls" in message.text for message in second) == 1



async def test_a_command_that_opens_a_window_is_shown_once_it_has_drawn(executor, control, monkeypatch):
    host = Host()
    run, lease = commands(host, control, executor)
    await lease.step()
    waited = []

    async def settled(seconds):
        waited.append(seconds)
        return await capture(executor.computer)

    monkeypatch.setattr(executor, "settled", settled)
    await run.run("hostname", 30)
    assert waited == []  # a command that starts nothing is shown at once
    result = await run.run("Start-Process notepad", 30, opens=True)
    assert waited == [PROGRAM_SECONDS] and result.ok and result.frame is not None


async def test_opening_a_page_brings_its_snapshot(executor, control):
    host = Host()
    run, lease = commands(host, control, executor)
    opened = {"content": [{"type": "text", "text": "## Pages\n1: about:blank\n2: https://example.com [selected]"}]}
    snapshot = {"content": [{"type": "text", "text": "## Latest page snapshot\nuid=2_0 RootWebArea"}]}
    replies = iter([opened, snapshot])

    async def call_tool(name, target, args, *, timeout):
        host.calls.append((name, target, args))
        return next(replies)

    host.call_tool = call_tool
    listed = [{"name": "browser_new_page", "description": "Open a page", "inputSchema": {
        "type": "object", "properties": {"url": {"type": "string"}}, "required": ["url"]}}]
    [new_page] = browser_tools(listed, run)
    assert "The page's snapshot comes with the result." in new_page.description
    await lease.step()
    message = await new_page.coroutine(SimpleNamespace(tool_call_id="c1"), url="https://example.com",
                                       needs_confirmation=False)
    assert [call[0] for call in host.calls[-2:]] == ["browser_new_page", "browser_take_snapshot"]
    assert host.calls[-1][2] == {"pageId": 2} and "RootWebArea" in message.content
