"""Sessions and roles."""
from dataclasses import dataclass


class Forbidden(Exception):
    pass


@dataclass(frozen=True)
class Session:
    user_id: int
    role: str = "customer"


def require_role(session, role: str) -> None:
    if session is None or session.role != role:
        raise Forbidden(role)
