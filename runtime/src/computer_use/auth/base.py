"""Shared by every sign-in method: the Identity a request comes from, and the Authenticator that finds it."""

import hashlib
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal, Protocol

from starlette.requests import HTTPConnection
from starlette.routing import Route

from computer_use.users import LOCAL_USER

Login = Literal["token", "proxy"]


@dataclass(frozen=True)
class Identity:
    # Letters and digits only, so it is safe in a path or a key whatever the name.
    id: str
    name: str


def identity(kind: str, name: str) -> Identity:
    """The id hashes method and name: one name from two methods is two people, and "/" or ".." never reaches a path."""
    return Identity(hashlib.sha256(f"{kind}:{name}".encode()).hexdigest()[:32], name)


# Neither no sign-in nor the shared token names a person, so both map to one local user.
LOCAL = Identity(LOCAL_USER, "Local user")


class Authenticator(Protocol):
    login: Login | None  # None when there is nothing to sign in to
    routes: Sequence[Route]  # open to anyone

    def identify(self, request: HTTPConnection) -> Identity | None:
        """Who sent the request, from what it carries; None (then 401) when it proves nobody."""
