from uuid import UUID

from uuid6 import uuid7


def new_id() -> UUID:
    """UUIDv7 primary key."""
    return uuid7()
