from __future__ import annotations

import base64
import json
from typing import Any
from uuid import UUID


def encode_cursor(payload: dict[str, Any]) -> str:
    raw = json.dumps(payload, default=str).encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def decode_cursor(cursor: str | None) -> dict[str, Any] | None:
    if not cursor:
        return None
    pad = "=" * (-len(cursor) % 4)
    raw = base64.urlsafe_b64decode(cursor + pad)
    return json.loads(raw)


def uuid_cursor(item_id: UUID, **extra: Any) -> str:
    return encode_cursor({"id": str(item_id), **extra})
