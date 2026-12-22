"""The runtime's entry point. Serves the HTTP API that every client uses."""

import argparse
import asyncio
import secrets
import sys

import uvicorn
from pydantic import SecretStr

from computer_use.auth import loopback
from computer_use.config import Settings, get_settings
from computer_use.server import create_app

MAX_STEPS = 60


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="computer-use-runtime", description="Serve the runtime's HTTP API.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    return parser


def open_to_anyone(settings: Settings, host: str) -> str | None:
    """Why the runtime won't serve without sign-in on an address others can reach, or None. An explicit CU_AUTH=none
    vouches that only this machine reaches it (a container port on the host's loopback), but not for CU_BIND."""
    if settings.auth != "none":
        return None
    if not loopback(settings.bind):
        return (f"Refusing to serve with no sign-in while CU_BIND={settings.bind} lets other machines in: set "
                "CU_AUTH=token with CU_AUTH_TOKEN, or CU_AUTH=proxy behind a sign-in proxy.")
    if loopback(host) or "auth" in settings.model_fields_set:
        return None
    return (f"Refusing to serve {host} with no sign-in: set CU_AUTH=token with CU_AUTH_TOKEN, or CU_AUTH=proxy behind a "
            "sign-in proxy; or CU_AUTH=none if only this machine can reach that address.")


def signed_in_link(settings: Settings) -> tuple[Settings, str]:
    """The settings with a token (new each start unless CU_AUTH_TOKEN), and a sign-in link with it after "#", which
    browsers never send, so no server or proxy logs it."""
    if settings.auth_token is None or not settings.auth_token.get_secret_value():
        settings = settings.model_copy(update={"auth_token": SecretStr(secrets.token_urlsafe(32))})
    return settings, f"{settings.web_url.rstrip('/')}/#token={settings.auth_token.get_secret_value()}"


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    settings = get_settings()
    if refused := open_to_anyone(settings, args.host):
        print(refused, file=sys.stderr)
        return 2
    if settings.auth == "token":
        settings, link = signed_in_link(settings)
        print(f"Sign in: {link}", flush=True)
    app = create_app(settings, MAX_STEPS)
    try:
        # Without proxy_headers, uvicorn keeps the connection's address rather than X-Forwarded-For (auth.proxy).
        config = uvicorn.Config(app, host=args.host, port=args.port, access_log=False, proxy_headers=False)
        asyncio.run(uvicorn.Server(config).serve())
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
