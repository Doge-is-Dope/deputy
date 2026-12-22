"""Identifies who each request comes from. There are no sessions: every request carries its own proof (CU_AUTH picks a
token or a sign-in proxy's header), so any number of runtimes can serve the same users."""

from starlette.datastructures import Headers
from starlette.requests import HTTPConnection
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from computer_use.auth.base import Authenticator
from computer_use.auth.none import NoAuthenticator, loopback, named_here
from computer_use.auth.proxy import ProxyAuthenticator
from computer_use.auth.token import TokenAuthenticator
from computer_use.config import Settings

__all__ = ["Authenticate", "build_authenticator", "loopback"]

# Other methods pass only from the page's own origin: a page elsewhere on the same site (another app on localhost, a
# sibling subdomain) also gets the cookie, and its forms or text/plain posts need no CORS preflight.
SAFE = frozenset({"GET", "HEAD", "OPTIONS"})
OWN = frozenset({"same-origin", "none"})  # Sec-Fetch-Site values for the page's own origin, or the address bar


def build_authenticator(settings: Settings) -> Authenticator:
    if settings.auth == "token":
        if settings.auth_token is None or not settings.auth_token.get_secret_value():
            raise ValueError("CU_AUTH=token needs a token (serve.py makes one when CU_AUTH_TOKEN is not set)")
        return TokenAuthenticator(settings.auth_token.get_secret_value())
    if settings.auth == "proxy":
        return ProxyAuthenticator(settings.auth_header, settings.auth_proxies)
    return NoAuthenticator()


class Authenticate:
    """The gate in front of the API: requests get an identity (except to the authenticator's routes) or a 401 telling
    the page how to sign in. Plain ASGI, so event streams pass through untouched."""

    def __init__(self, app: ASGIApp, authenticator: Authenticator):
        self.app = app
        self.authenticator = authenticator
        self.open = frozenset(route.path for route in authenticator.routes)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not scope["path"].startswith("/api/"):
            return await self.app(scope, receive, send)
        headers = Headers(scope=scope)
        if self.authenticator.login is None and not named_here(headers.get("host", "")):
            refused = {"error": "refused: with no sign-in, the runtime answers only to localhost"}
            return await JSONResponse(refused, 403)(scope, receive, send)
        site = headers.get("sec-fetch-site")  # browsers send it, the CLI doesn't
        if scope["method"] not in SAFE and site is not None and site not in OWN:
            return await JSONResponse({"error": "refused: sent from another site"}, 403)(scope, receive, send)
        if scope["path"] not in self.open:
            identity = self.authenticator.identify(HTTPConnection(scope))
            if identity is None:
                answer = {"error": "sign in first", "login": self.authenticator.login}
                return await JSONResponse(answer, 401)(scope, receive, send)
            scope.setdefault("state", {})["identity"] = identity
        await self.app(scope, receive, send)
