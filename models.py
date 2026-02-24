from __future__ import annotations

from dataclasses import dataclass, asdict
from typing import Any


@dataclass
class ContactRecord:
    """Canonical contact structure used across Excel + Zoom API."""

    source_row: int
    display_name: str
    first_name: str = ""
    last_name: str = ""
    nickname: str = ""
    email: str = ""
    main_phone: str = ""
    home_phone: str = ""
    location: str = ""
    account_number: str = ""

    # Zoom-side fields
    contact_id: str = ""

    # Cached normalized values
    norm_display_name: str = ""
    norm_email: str = ""
    norm_main_phone: str = ""

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class Counters:
    created: int = 0
    updated: int = 0
    skipped: int = 0
    deleted: int = 0
    errors: int = 0

    def to_dict(self) -> dict[str, int]:
        return {
            "created": self.created,
            "updated": self.updated,
            "skipped": self.skipped,
            "deleted": self.deleted,
            "errors": self.errors,
        }
