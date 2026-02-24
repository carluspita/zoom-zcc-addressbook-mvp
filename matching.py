from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

from models import ContactRecord
from utils import contains_any_keyword, normalize_phone, normalize_text


@dataclass
class MatchDecision:
    action: str  # create | update | skip
    reason: str
    existing: ContactRecord | None = None


def is_dummy_contact(contact: ContactRecord, dummy_keywords: Iterable[str]) -> bool:
    return contains_any_keyword(
        [contact.display_name, contact.first_name, contact.last_name, contact.nickname],
        dummy_keywords,
    )


def _first_non_empty(*values: str) -> str:
    for v in values:
        if normalize_text(v):
            return v
    return ""


def normalize_existing_contact(raw: dict, index: int = 0) -> ContactRecord:
    """
    Convert a Zoom contact JSON object to ContactRecord defensively.
    Handles common variations seen in API / exports.
    """
    contact_id = str(raw.get("contact_id") or raw.get("id") or raw.get("ID") or "")
    display_name = str(raw.get("display_name") or raw.get("Display Name") or "").strip()
    first_name = str(raw.get("first_name") or raw.get("First Name") or "").strip()
    last_name = str(raw.get("last_name") or raw.get("Last Name") or "").strip()
    nickname = str(raw.get("nickname") or raw.get("Nick Name") or raw.get("Nickname") or "").strip()
    email = str(raw.get("email") or raw.get("Email") or "").strip()

    # phone_numbers may be list[str] or list[dict]
    main_phone = ""
    phone_numbers = raw.get("phone_numbers")
    if isinstance(phone_numbers, list) and phone_numbers:
        first = phone_numbers[0]
        if isinstance(first, dict):
            number = str(first.get("number") or "").strip()
            code = str(first.get("code") or "").strip()
            if number and code and not number.startswith("+") and code.startswith("+"):
                main_phone = f"{code}{number}"
            else:
                main_phone = _first_non_empty(number, str(first))
        else:
            main_phone = str(first).strip()

    # Fallbacks from export-style keys
    if not main_phone:
        main_phone = str(raw.get("Phone Number (Main)") or raw.get("phone_number") or "").strip()

    location = str(raw.get("location") or raw.get("Location") or "").strip()
    account_number = str(raw.get("account_number") or raw.get("Account Number") or "").strip()

    rec = ContactRecord(
        source_row=index,
        contact_id=contact_id,
        display_name=display_name or _first_non_empty(f"{first_name} {last_name}".strip(), email, main_phone),
        first_name=first_name,
        last_name=last_name,
        nickname=nickname,
        email=email,
        main_phone=main_phone,
        location=location,
        account_number=account_number,
    )
    rec.norm_display_name = normalize_text(rec.display_name)
    rec.norm_email = normalize_text(rec.email)
    rec.norm_main_phone = normalize_phone(rec.main_phone)
    return rec


class MatchEngine:
    def __init__(self, existing_contacts: list[ContactRecord]) -> None:
        self.existing_contacts = existing_contacts
        self.by_name: dict[str, ContactRecord] = {}
        self.by_email: dict[str, ContactRecord] = {}
        self.by_phone: dict[str, ContactRecord] = {}
        self._build_indexes()

    def _build_indexes(self) -> None:
        for c in self.existing_contacts:
            if c.norm_display_name and c.norm_display_name not in self.by_name:
                self.by_name[c.norm_display_name] = c
            if c.norm_email and c.norm_email not in self.by_email:
                self.by_email[c.norm_email] = c
            if c.norm_main_phone and c.norm_main_phone not in self.by_phone:
                self.by_phone[c.norm_main_phone] = c

    def decide(self, incoming: ContactRecord, dummy_keywords: Iterable[str]) -> MatchDecision:
        if is_dummy_contact(incoming, dummy_keywords):
            return MatchDecision(action="skip", reason="dummy_keyword_match")

        if not any([incoming.norm_display_name, incoming.norm_email, incoming.norm_main_phone]):
            return MatchDecision(action="skip", reason="empty_identity_fields")

        name_match = self.by_name.get(incoming.norm_display_name) if incoming.norm_display_name else None
        email_match = self.by_email.get(incoming.norm_email) if incoming.norm_email else None
        phone_match = self.by_phone.get(incoming.norm_main_phone) if incoming.norm_main_phone else None

        # Priority: display_name > email > phone, per user requirement emphasis.
        chosen = name_match or email_match or phone_match
        if not chosen:
            return MatchDecision(action="create", reason="no_match")

        # Detect conflict (e.g., name matches one contact, email matches another)
        distinct_ids = {
            c.contact_id for c in [name_match, email_match, phone_match] if c and c.contact_id
        }
        if len(distinct_ids) > 1:
            return MatchDecision(
                action="update",
                reason="conflict_multiple_matches_using_priority",
                existing=chosen,
            )

        match_reason = (
            "match_display_name"
            if name_match
            else "match_email"
            if email_match
            else "match_phone"
        )
        return MatchDecision(action="update", reason=match_reason, existing=chosen)
