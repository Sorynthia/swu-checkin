"""Small live-login verification helper; shares the production auth flow."""

from get_info import get_token


def verify(username: str, password: str, timeout: int = 10) -> bool:
    """Return whether the current SWU login flow can exchange a valid token."""
    return bool(get_token(username, password, timeout))
