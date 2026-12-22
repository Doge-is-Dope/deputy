"""Run failure codes for the web UI. Exception details appear only in the user's copyable report."""

import anthropic
import openai
from langgraph.errors import GraphRecursionError

# Raised by either model SDK once its own retries are used up. Timeouts count as connection errors.
CONNECTION_ERRORS = (openai.APIConnectionError, anthropic.APIConnectionError)
STATUS_ERRORS = (openai.APIStatusError, anthropic.APIStatusError)
# Any other model API error: one sent inside an open stream, with no failing status.
API_ERRORS = (openai.APIError, anthropic.APIError)


def streamed_type(error: openai.APIError | anthropic.APIError) -> str:
    """The type of an error sent in an open stream. OpenAI's body is the error; Anthropic's is the event holding it."""
    body = error.body if isinstance(error.body, dict) else {}
    inner = body.get("error")
    return str((inner if isinstance(inner, dict) else body).get("type") or "")


def failed_in_stream(error: BaseException) -> bool:
    """Whether the API failed on its side inside an open stream (overloaded, internal error, rate limit), so a retry
    may help. The SDK retries statuses and connections itself but not a stream under way. A rejected request would
    fail again."""
    if isinstance(error, CONNECTION_ERRORS) or (isinstance(error, STATUS_ERRORS) and error.status_code >= 400):
        return False
    return isinstance(error, API_ERRORS) and streamed_type(error) != "invalid_request_error"


def error_code(error: BaseException) -> str:
    """Why a run failed:

    E-DESKTOP        the desktop could not be seen or used (no display, failed screenshot or input, hung command)
    E-MODEL-KEY      the model API refused the key or the account (401, 403)
    E-MODEL-LIMIT    the model API's rate or usage limit (429)
    E-MODEL-DOWN     the model API was unreachable, timed out, or failed on its side (5xx, or in an open stream)
    E-MODEL-REQUEST  the model API rejected the request: too long, unknown model, unreadable image (other 4xx)
    E-CALL-LIMIT     the main agent called its model too many times without replying
    E-UNKNOWN        anything else

    The runtime's own errors carry their code in `failure_code`.
    """
    if code := getattr(error, "failure_code", None):
        return code
    if isinstance(error, CONNECTION_ERRORS):
        return "E-MODEL-DOWN"
    if isinstance(error, STATUS_ERRORS) and error.status_code >= 400:
        if error.status_code in (401, 403):
            return "E-MODEL-KEY"
        if error.status_code == 429:
            return "E-MODEL-LIMIT"
        return "E-MODEL-DOWN" if error.status_code >= 500 else "E-MODEL-REQUEST"
    if isinstance(error, API_ERRORS):
        kind = streamed_type(error)
        if kind.startswith("rate_limit"):
            return "E-MODEL-LIMIT"
        return "E-MODEL-REQUEST" if kind == "invalid_request_error" else "E-MODEL-DOWN"
    if isinstance(error, GraphRecursionError):
        return "E-CALL-LIMIT"
    return "E-UNKNOWN"
