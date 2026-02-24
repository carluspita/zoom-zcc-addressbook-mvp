from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime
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
    second_phone: str = ""
    second_phone_label: str = ""
    location: str = ""
    account_number: str = ""

    # Zoom-side fields
    contact_id: str = ""

    # Cached normalized values
    norm_display_name: str = ""
    norm_email: str = ""
    norm_main_phone: str = ""
    norm_second_phone: str = ""
    norm_account_number: str = ""

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class PreviewRow:
    preview_id: str
    source_row: int
    action: str  # create | update | skip | conflict
    reason: str
    incoming: ContactRecord
    existing: ContactRecord | None = None
    candidates: list[ContactRecord] = field(default_factory=list)
    resolved_action: str = ""  # update | skip
    resolved_contact_id: str = ""
    notes: str = ""

    def get_resolved_existing(self) -> ContactRecord | None:
        if not self.resolved_contact_id:
            return None
        if self.existing and self.existing.contact_id == self.resolved_contact_id:
            return self.existing
        for cand in self.candidates:
            if cand.contact_id == self.resolved_contact_id:
                return cand
        return None

    @property
    def effective_action(self) -> str:
        if self.action != "conflict":
            return self.action
        return self.resolved_action or "conflict"

    @property
    def display_action(self) -> str:
        if self.action != "conflict":
            return self.action.capitalize()
        if self.resolved_action == "update":
            return "Conflict→Update"
        if self.resolved_action == "skip":
            return "Conflict→Skip"
        return "Conflict"

    @property
    def is_unresolved_conflict(self) -> bool:
        return self.action == "conflict" and not self.resolved_action


@dataclass
class SyncPreview:
    address_book_id: str
    rows: list[PreviewRow]
    created_at: str = field(default_factory=lambda: datetime.now().isoformat(timespec="seconds"))
    source_excel_path: str = ""
    preview_log_path: str = ""

    def get_row(self, preview_id: str) -> PreviewRow | None:
        for row in self.rows:
            if row.preview_id == preview_id:
                return row
        return None

    def unresolved_conflicts(self) -> list[PreviewRow]:
        return [r for r in self.rows if r.is_unresolved_conflict]


@dataclass
class Counters:
    created: int = 0
    updated: int = 0
    skipped: int = 0
    deleted: int = 0
    errors: int = 0
    conflicts: int = 0

    def to_dict(self) -> dict[str, int]:
        return {
            "created": self.created,
            "updated": self.updated,
            "skipped": self.skipped,
            "deleted": self.deleted,
            "errors": self.errors,
            "conflicts": self.conflicts,
        }
