"""Admin authorization (synthetic token for the fixture)."""
import hmac
import os


class Forbidden(Exception):
    pass


def require_admin(token: str) -> None:
    expected = os.environ.get("SHOP_ADMIN_TOKEN", "")
    if not expected or not hmac.compare_digest(token or "", expected):
        raise Forbidden("admin token required")
