"""A sign-in proxy names the user in a header, trusted only from the proxy's addresses (the connection's own, never a
forwarded one), since anyone else could set it."""

import ipaddress

from starlette.requests import HTTPConnection

from computer_use.auth.base import Identity, identity


class ProxyAuthenticator:
    login = "proxy"
    routes = ()

    def __init__(self, header: str, proxies: str):
        self.header = header
        self.proxies = [ipaddress.ip_network(each.strip()) for each in proxies.split(",") if each.strip()]

    def identify(self, request: HTTPConnection) -> Identity | None:
        if request.client is None:
            return None
        try:
            address = ipaddress.ip_address(request.client.host)
        except ValueError:
            return None
        user = request.headers.get(self.header, "").strip()
        return identity("proxy", user) if user and any(address in proxy for proxy in self.proxies) else None
