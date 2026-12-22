"""The computers a user saved, with secrets sealed (AES-GCM) and bound to their user, desktop and field so a copy won't
open elsewhere. Pointing a desktop somewhere else drops its secrets, so a password never reaches another host."""

import base64
import itertools
import os
import random
import re
from dataclasses import asdict, dataclass, fields, replace
from typing import Protocol

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from computer_use.computers import NAME_TAKEN, NO_SECRET_KEY, Refused
from computer_use.native.mcp import Connection
from computer_use.users import user_id

DESKTOP_ID = re.compile(r"[0-9a-z][0-9a-z-]{0,63}")
# rdp: a computer reached over Remote Desktop; local: a Linux desktop this host starts. The stores delete other kinds
# (x11, saved by earlier versions).
KINDS = ("rdp", "local")
MAX_NAME = 80
SECRET_FIELDS = ("password", "tools_url")
# Changing any of these points the desktop elsewhere, which drops its stored secrets.
WHERE = ("kind", "os", "address", "username", "domain")
NONCE_BYTES = 12
# A created computer's name: one of each, in English whatever the page's language.
ADJECTIVES = ("Curious", "Sleepy", "Brave", "Calm", "Clever", "Gentle", "Lively", "Merry", "Patient", "Quiet", "Swift",
              "Witty")
ANIMALS = ("Otter", "Heron", "Badger", "Pangolin", "Owl", "Deer", "Turtle", "Lynx", "Squirrel", "Egret", "Macaque",
           "Muntjac")


@dataclass(frozen=True)
class DesktopSpec:
    """A saved computer. Secrets are kept apart; `has_password` and `has_tools` only say whether it has them."""

    id: str
    name: str
    kind: str  # how it is reached, one of KINDS
    address: str = ""  # rdp: host[:port]; local: none
    os: str = "windows"  # follows the kind: a local computer runs Linux, a remote one Windows
    username: str = ""
    domain: str = ""  # Windows only
    tools_address: str = ""  # the saved Windows Tools URL's host:port, without its token, for the page to show
    has_password: bool = False
    has_tools: bool = False  # a Windows Tools URL is saved


@dataclass(frozen=True)
class Secrets:
    """A desktop's secrets. On saving, None keeps what is stored and "" removes it."""

    password: str | None = None
    tools_url: str | None = None  # the Windows Tools host as one URL, with its token


class SealError(Refused):
    """No key, or not the key the secret was sealed with."""

    def __init__(self, message: str):
        super().__init__(message, NO_SECRET_KEY)


class DesktopNameTaken(Refused):
    def __init__(self, name: str):
        super().__init__(f"a computer named {name} is saved already", NAME_TAKEN)


class DesktopStore(Protocol):
    async def list(self, user: str) -> list[DesktopSpec]: ...  # in the order saved

    async def get(self, user: str, id: str) -> DesktopSpec | None: ...

    async def save(self, user: str, spec: DesktopSpec, secrets: Secrets = Secrets()) -> DesktopSpec:
        """Adds or replaces by id. ValueError for a malformed desktop, or a secret with no key to seal it. A name
        belongs to at most one desktop per user."""

    async def secrets(self, user: str, id: str) -> Secrets:
        """Unsealed ("" for missing ones); SealError if they can't be."""

    async def delete(self, user: str, id: str) -> bool: ...


class Sealer:
    """Seals and opens secrets with one key: CU_SECRET_KEY, 32 bytes in URL-safe base64."""

    def __init__(self, key: str):
        try:
            raw = base64.urlsafe_b64decode(key + "=" * (-len(key) % 4))
        except ValueError:
            raw = b""
        if len(raw) != 32:
            raise ValueError("CU_SECRET_KEY must be 32 bytes in URL-safe base64, as "
                             "`python -c \"import base64,os;print(base64.urlsafe_b64encode(os.urandom(32)).decode())\"` "
                             "prints")
        self._aead = AESGCM(raw)

    def seal(self, text: str, *bound: str) -> str:
        nonce = os.urandom(NONCE_BYTES)
        sealed = self._aead.encrypt(nonce, text.encode(), "\0".join(bound).encode())
        return base64.urlsafe_b64encode(nonce + sealed).decode()

    def open(self, sealed: str, *bound: str) -> str:
        data = base64.urlsafe_b64decode(sealed)
        try:
            return self._aead.decrypt(data[:NONCE_BYTES], data[NONCE_BYTES:], "\0".join(bound).encode()).decode()
        except InvalidTag:
            raise SealError("a saved secret does not open with this CU_SECRET_KEY: enter it again") from None


def desktop_key(user: str, id: str) -> tuple[str, str]:
    """(user, id) if both are valid, since they name folders; ValueError otherwise."""
    if not DESKTOP_ID.fullmatch(id):
        raise ValueError(f"not a computer's id: {id!r}")
    return user_id(user), id


def tidy(name: str) -> str:
    return " ".join(name.split())[:MAX_NAME].rstrip()


def numbered(name: str, number: int) -> str:
    """`name`, then " 2", " 3"… from the second on, within MAX_NAME."""
    suffix = f" {number}" if number > 1 else ""
    return tidy(name)[:MAX_NAME - len(suffix)].rstrip() + suffix


def fun_name(taken: set[str]) -> str:
    """A random adjective and animal not in `taken`; once all are, any of them (save_numbered then numbers it)."""
    names = [f"{adjective} {animal}" for adjective in ADJECTIVES for animal in ANIMALS]
    return random.choice([name for name in names if name not in taken] or names)


async def save_numbered(store: DesktopStore, user: str, spec: DesktopSpec, secrets: Secrets = Secrets()) -> DesktopSpec:
    """Saves `spec` under the first of its numbered names that none of the user's other computers has."""
    while True:
        taken = {each.name for each in await store.list(user) if each.id != spec.id}
        name = next(name for number in itertools.count(1) if (name := numbered(spec.name, number)) not in taken)
        try:
            return await store.save(user, replace(spec, name=name), secrets)
        except DesktopNameTaken:  # taken since listed
            continue


def tools_address(url: str) -> str:
    """The Windows Tools URL's host:port, without its token; ValueError naming the URL's shape if it is not one."""
    found = Connection.from_url(url)
    return f"[{found.address}]:{found.port}" if ":" in found.address else f"{found.address}:{found.port}"


def checked(spec: DesktopSpec) -> DesktopSpec:
    """The spec as stored, name tidied; ValueError if malformed."""
    name, address, username, domain = tidy(spec.name), spec.address.strip(), spec.username, spec.domain
    if not DESKTOP_ID.fullmatch(spec.id):
        raise ValueError("id must be lowercase letters, digits and dashes")
    if spec.kind not in KINDS:
        raise ValueError(f"kind must be one of {', '.join(KINDS)}")
    if spec.os != ("linux" if spec.kind == "local" else "windows"):
        raise ValueError("a local computer runs Linux, and a remote one Windows")
    if spec.kind == "local" and (address or username or domain):
        raise ValueError("a local computer takes no address, user or domain")
    if spec.kind != "local" and not address:
        raise ValueError("a computer needs an address")
    if not name:
        raise ValueError("a computer needs a name")
    if not all(each.isprintable() for each in (address, username, domain)):  # rdp-session.sh passes one per line
        raise ValueError("address, username and domain must be on one line")
    return DesktopSpec(spec.id, name, spec.kind, address, spec.os, username, domain)


def record(user: str, spec: DesktopSpec, secrets: Secrets, before: dict | None, sealer: Sealer | None) -> dict:
    """The spec and sealed secrets a store keeps. Secrets from `before` stay unless replaced or the desktop now points
    elsewhere; the Windows Tools address goes with its URL."""
    spec = checked(spec)
    if before is not None and (before["kind"] == "local") != (spec.kind == "local"):  # its files stay with its kind
        raise ValueError("a local computer stays local, and a remote one remote")
    if secrets.password and spec.kind == "local":
        raise ValueError("a local computer takes no password")
    if secrets.tools_url and spec.os != "windows":
        raise ValueError("only a Windows computer takes a Windows Tools URL")
    address = tools_address(secrets.tools_url) if secrets.tools_url else ""  # checked before any is sealed
    plain = {key: value for key, value in asdict(spec).items() if not key.startswith("has_")}
    moved = before is None or any(getattr(spec_of(before), key) != plain[key] for key in WHERE)
    kept = {key: "" if moved else before.get(key, "") for key in (*SECRET_FIELDS, "tools_address")}
    for key in SECRET_FIELDS:
        value = getattr(secrets, key)
        if value is None:
            continue
        if value and sealer is None:
            raise SealError("set CU_SECRET_KEY to save a password or a Windows Tools URL")
        kept[key] = sealer.seal(value, user, spec.id, key) if value else ""
    if secrets.tools_url is not None:
        kept["tools_address"] = address
    return {**plain, **kept}


SPEC_FIELDS = tuple(each.name for each in fields(DesktopSpec) if not each.name.startswith("has_"))


def spec_of(stored: dict) -> DesktopSpec:
    found = {key: stored[key] for key in SPEC_FIELDS if key in stored}
    return DesktopSpec(**found, has_password=bool(stored.get("password")), has_tools=bool(stored.get("tools_url")))


def secrets_of(stored: dict, user: str, sealer: Sealer | None) -> Secrets:
    opened = {}
    for key in SECRET_FIELDS:
        sealed = stored.get(key, "")
        if sealed and sealer is None:
            raise SealError("CU_SECRET_KEY is not set, so saved secrets cannot be opened")
        opened[key] = sealer.open(sealed, user, stored["id"], key) if sealed else ""
    return Secrets(**opened)
