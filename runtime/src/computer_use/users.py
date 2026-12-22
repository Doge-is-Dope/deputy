"""User keys shared by authentication, sessions and user-scoped stores."""

import re

LOCAL_USER = "local"  # when nobody signed in (auth.LOCAL)
# As auth makes it: "local" or 32 hex characters.
_USER_ID = re.compile(r"[0-9a-z]{1,64}")


def user_id(user: str) -> str:
    """ValueError if malformed."""
    if not _USER_ID.fullmatch(user):
        raise ValueError(f"not a user id: {user!r}")
    return user
