"""Talks to the host over MCP on HTTPS, at the address one URL gives. Stateless (2026-07-28): no handshake, and each
request carries its own version and capabilities. No call is retried."""

import asyncio
import hashlib
import http.client
import json
import re
import ssl
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from urllib.parse import unquote, urlencode, urlsplit

from computer_use.native import HostError

PROTOCOL = "2026-07-28"
# What every MCP request says about the client, in its _meta.
CLIENT = {
    "io.modelcontextprotocol/protocolVersion": PROTOCOL,
    "io.modelcontextprotocol/clientInfo": {"name": "computer-use", "version": "1"},
    "io.modelcontextprotocol/clientCapabilities": {},
}
# A JSON-RPC error the host answers before running anything: unknown tool, malformed target or missing _meta.
INVALID_PARAMS = -32602
# The host's own lease protocol beside MCP; models never see it.
CONTROL = ("control.resume", "control.heartbeat", "control.takeover")
Post = Callable[[str, dict, float], dict]
# A request with a raw body (method, path, body, headers, timeout, the most body bytes to read or None for all): its
# status and body.
Send = Callable[[str, str, bytes, dict, float, int | None], tuple[int, bytes]]
URL_SHAPE = "https://<token>@<address>:<port>/<certificate SHA-256>"
# The most of a file call's JSON reply that is read and parsed: a host's reply is never trusted.
ENVELOPE_BYTES = 64 * 1024


@dataclass(frozen=True)
class Connection:
    """A host's address, token, and certificate SHA-256."""

    address: str
    port: int
    token: str
    fingerprint: str

    @classmethod
    def from_url(cls, url: str) -> "Connection":
        """Parses the host's URL, shaped like `URL_SHAPE`. The port defaults to 8767."""
        parts = urlsplit(url.strip())
        fingerprint = parts.path.strip("/").lower()
        if parts.scheme != "https" or not parts.hostname or not parts.username or not re.fullmatch("[0-9a-f]{64}", fingerprint):
            raise ValueError(f"A Windows Tools URL must be {URL_SHAPE}.")
        return cls(parts.hostname, parts.port or 8767, unquote(parts.username), fingerprint)


def check_certificate(connection: Connection, certificate: bytes) -> None:
    """Refuses a host whose certificate isn't its URL's, before the token is sent."""
    if hashlib.sha256(certificate).hexdigest() != connection.fingerprint:
        raise HostError(
            "certificate_changed",
            "The Windows Tools host's certificate is not the one in the computer's Windows Tools URL. If the host was "
            "set up again, put its new line in the computer's settings.",
            sent=False,
        )


def https(connection: Connection) -> tuple[Post, Send]:
    """Functions posting JSON to the host and sending it a raw body, the token only after the certificate matches. An
    MCP request also names its method and tool in headers, as the host checks before reading the body."""
    context = ssl.create_default_context()
    # The host signs its own certificate, so the fingerprint is the check.
    context.check_hostname, context.verify_mode = False, ssl.CERT_NONE

    def post(path: str, body: dict, timeout: float) -> dict:
        status, text = send("POST", path, json.dumps(body, ensure_ascii=False).encode(), {
            "Content-Type": "application/json", "Accept": "application/json, text/event-stream",
            **(mcp_headers(body) if path == "/mcp" else {}),
        }, timeout, None)
        if status not in (200, 202):
            # 400: refused before reading the call, such as a version or header it does not accept.
            raise HostError("http_error", f"The Windows Tools host answered HTTP {status}.", sent=status != 400)
        message = json.loads(text) if text else {}
        if not isinstance(message, dict):
            raise HostError("protocol_error", "The Windows Tools host did not reply with a JSON object.")
        return message

    def send(method: str, path: str, body: bytes, headers: dict, timeout: float, limit: int | None) -> tuple[int, bytes]:
        client = http.client.HTTPSConnection(connection.address, connection.port, timeout=timeout, context=context)
        try:
            try:
                client.connect()
                check_certificate(connection, client.sock.getpeercert(binary_form=True))
            except OSError as error:
                raise HostError("unreachable", (
                    f"The Windows Tools host did not answer: {error}. Sign in to Windows as its account and allow port "
                    f"{connection.port}; if the computer's address changed, run the installer again and put its new "
                    "line in the computer's settings."
                ), sent=False) from None
            try:
                client.request(method, path, body, {
                    "Authorization": f"Bearer {connection.token}", "MCP-Protocol-Version": PROTOCOL, **headers,
                })
                response = client.getresponse()
                text = response.read() if limit is None else response.read(limit)
                if limit is not None and len(text) < limit and response.length:  # ended before its stated length
                    raise http.client.IncompleteRead(text, response.length)
            except (OSError, http.client.HTTPException) as error:
                raise HostError("no_reply", f"The Windows Tools host did not reply: {error}") from None
            if response.status == 401:
                raise HostError("unauthorized", (
                    "The Windows Tools host refused the token in the computer's Windows Tools URL. Copy the installer's "
                    "line into the computer's settings again."
                ), sent=False)
            return response.status, text
        finally:
            client.close()

    return post, send


def mcp_headers(body: dict) -> dict[str, str]:
    """The method and, for a tool call, the tool's name, mirrored from the body. Tool names are ASCII, sent as is."""
    headers = {"Mcp-Method": body["method"]}
    if body["method"] == "tools/call":
        headers["Mcp-Name"] = body["params"]["name"]
    return headers


class McpChannel:
    def __init__(self, post: Post, send: Send | None = None):
        self.post, self.send = post, send

    async def call(self, method: str, target: dict | None = None, args: dict | None = None, *, timeout: float = 5) -> dict:
        if method in CONTROL:
            message = {"version": 1, "id": uuid.uuid4().hex, "method": method, "target": target, "args": {}}
            return _result(await self._post("/connector/control", message, timeout))
        name = "windows_" + re.sub("[A-Z]", lambda upper: "_" + upper[0].lower(), method.replace(".", "_"))
        return await self.call_tool(name, target, args or {}, timeout=timeout)

    async def call_tool(self, name: str, target: dict | None, args: dict, *, timeout: float) -> dict:
        meta = CLIENT if target is None else {**CLIENT, "windows-tools/target": target}
        params: dict = {"name": name, "arguments": args, "_meta": meta}
        reply = await self._rpc("tools/call", params, uuid.uuid4().hex, timeout)
        return _result(_reply(reply).get("structuredContent"))

    async def tools(self, *, timeout: float = 5) -> list[dict]:
        """As MCP lists them; listing runs nothing."""
        try:
            listed = _reply(await self._rpc("tools/list", {"_meta": CLIENT}, uuid.uuid4().hex, timeout)).get("tools")
        except HostError as error:
            raise HostError(error.code, str(error), sent=False) from None
        if not isinstance(listed, list):
            raise HostError("protocol_error", "The Windows Tools host listed no tools.", sent=False)
        return listed

    async def put_file(self, target: dict, folder: str, name: str, data: bytes, *, timeout: float) -> str:
        """Places a file for the lease's target unless one of its name is there; where it is on the computer."""
        reply = await self._send("PUT", target, {"folder": folder, "name": name}, data, timeout, ENVELOPE_BYTES + 1)
        return _path(*reply, "a placed file")

    async def make_folder(self, target: dict, folder: str, *, timeout: float) -> str:
        """A PUT without a name makes the folder."""
        return _path(*await self._send("PUT", target, {"folder": folder}, b"", timeout, ENVELOPE_BYTES + 1), "a folder")

    async def get_file(self, target: dict, folder: str, name: str, *, limit: int, timeout: float) -> bytes:
        """The file's bytes on HTTP 200; a refusal comes as another status with the usual error envelope."""
        status, body = await self._send("GET", target, {"folder": folder, "name": name}, b"", timeout, limit + 1)
        if status != 200:
            raise _refusal(status, body)
        return body

    async def _send(self, method: str, target: dict, query: dict, data: bytes, timeout: float,
                    limit: int | None) -> tuple[int, bytes]:
        """A request to /connector/files for the lease's target; the host checks the lease as for a command."""
        if self.send is None:
            raise HostError("files_unsupported", "This connection cannot send files.", sent=False)
        path = "/connector/files?" + urlencode({**query, "hostInstance": target["hostInstance"],
                                                 "controlEpoch": target["controlEpoch"]})
        headers = {"Content-Type": "application/octet-stream"} if method == "PUT" else {}
        return await asyncio.to_thread(self.send, method, path, data, headers, timeout, limit)

    async def _rpc(self, method: str, params: dict, identity: str, timeout: float) -> dict:
        return await self._post("/mcp", {"jsonrpc": "2.0", "id": identity, "method": method, "params": params}, timeout)

    async def _post(self, path: str, body: dict, timeout: float) -> dict:
        try:
            return await asyncio.to_thread(self.post, path, body, timeout)
        except (ValueError, RecursionError):
            raise HostError("protocol_error", "The Windows Tools host's reply was not JSON.") from None


def _envelope(body: bytes) -> object:
    """A file call's JSON reply; None when it is not small JSON."""
    if len(body) > ENVELOPE_BYTES:
        return None
    try:
        return json.loads(body)
    except (ValueError, RecursionError):
        return None


def _refusal(status: int, body: bytes) -> HostError:
    """Why a file call was refused: its error envelope's reason, else the status."""
    try:
        _result(_envelope(body))
    except HostError as error:
        if error.code != "protocol_error":
            return error
    return HostError("http_error", f"The Windows Tools host answered HTTP {status}.")


def _path(status: int, body: bytes, what: str) -> str:
    """The path a file call's reply gives."""
    if status != 200:
        raise _refusal(status, body)
    path = _result(_envelope(body)).get("path")
    if not isinstance(path, str):
        raise HostError("protocol_error", f"The Windows Tools host's reply was not {what}.")
    return path


def _reply(message: dict) -> dict:
    if isinstance(error := message.get("error"), dict):
        text = f"The Windows Tools host refused the request: {error.get('message', 'no reason given')}."
        raise HostError("protocol_error", text, sent=error.get("code") != INVALID_PARAMS)
    if not isinstance(message.get("result"), dict):
        raise HostError("protocol_error", "The Windows Tools host's reply had no result.")
    return message["result"]


def _result(envelope: object) -> dict:
    """Unwraps a call's result, or raises its error."""
    if not isinstance(envelope, dict):
        raise HostError("protocol_error", "The Windows Tools host's reply had no result.")
    if error := envelope.get("error"):
        if not isinstance(error, dict) or not isinstance(error.get("code"), str):
            raise HostError("protocol_error", "The Windows Tools host's error had no code.")
        raise HostError(error["code"], error.get("message", "The call failed."), sent=error.get("delivery") != "not_sent")
    if not isinstance(envelope.get("result"), dict):
        raise HostError("protocol_error", "The Windows Tools host's reply had no result.")
    return envelope["result"]
