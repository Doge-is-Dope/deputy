"""No sign-in. Anyone who reaches the runtime by this machine's own name is the local user. serve.py allows this
only on the loopback address, unless CU_AUTH=none is set explicitly."""

import ipaddress
from urllib.parse import urlsplit

from starlette.requests import HTTPConnection

from computer_use.auth.base import LOCAL, Identity


class NoAuthenticator:
    login = None
    routes = ()

    def identify(self, request: HTTPConnection) -> Identity:
        return LOCAL


def loopback(host: str) -> bool:
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return host == "localhost"


def named_here(host: str) -> bool:
    """Whether the Host header names this machine: with no sign-in, only this tells a DNS-rebinding page apart."""
    try:
        return loopback(urlsplit(f"//{host}").hostname or "")
    except ValueError:  # e.g. "[::1" with no "]"
        return False
