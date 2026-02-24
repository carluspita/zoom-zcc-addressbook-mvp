from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable

from models import ContactRecord
from utils import (
    contains_any_keyword,
    normalize_account_number,
    normalize_phone_label,
    normalize_phone_match,
    normalize_text,
)


@dataclass
class MatchDecision:
    action: str  # create | update | skip | conflict
    reason: str
    existing: ContactRecord | None = None
    candidates: list[ContactRecord] = field(default_factory=list)


@dataclass
class ExistingIndexes:
    by_account: dict[str, list[ContactRecord]] = field(default_factory=dict)
    by_name: dict[str, list[ContactRecord]] = field(default_factory=dict)
    by_email: dict[str, list[ContactRecord]] = field(default_factory=dict)
    by_phone: dict[str, list[ContactRecord]] = field(default_factory=dict)


def is_dummy_contact(contact: ContactRecord, dummy_keywords: Iterable[str]) -> bool:
    return contains_any_keyword(
        [contact.display_name, contact.first_name, contact.last_name, contact.nickname],
        dummy_keywords,
    )


def _index_append(index: dict[str, list[ContactRecord]], key: str, item: ContactRecord) -> None:
    if not key:
        return
    index.setdefault(key, []).append(item)


def _first_non_empty(*values: str) -> str:
    for v in values:
        if normalize_text(v):
            return v
    return ""


def _extract_email(raw: dict) -> str:
    # Zoom may return email as a string or list under emails.
    direct = str(raw.get("email") or raw.get("Email") or "").strip()
    if direct:
        return direct
    emails = raw.get("emails")
    if isinstance(emails, list):
        for item in emails:
            if isinstance(item, str) and item.strip():
                return item.strip()
            if isinstance(item, dict):
                for key in ("email", "value", "address"):
                    val = str(item.get(key) or "").strip()
                    if val:
                        return val
    return ""


def _extract_phones(raw: dict) -> tuple[str, str, str]:
    """Returns main_phone, second_phone, second_label."""
    main_phone = ""
    second_phone = ""
    second_label = ""

    phones = raw.get("phones")
    if isinstance(phones, list):
        parsed: list[tuple[str, str]] = []
        for p in phones:
            if isinstance(p, dict):
                number = str(p.get("number") or p.get("phone_number") or p.get("value") or "").strip()
                if not number and p.get("code") and p.get("number"):
                    number = f"{p.get('code')}{p.get('number')}".strip()
                label = normalize_phone_label(p.get("label") or p.get("type") or p.get("phone_type") or "other")
                if number:
                    parsed.append((number, label))
            elif isinstance(p, str) and p.strip():
                parsed.append((p.strip(), "other"))

        if parsed:
            # Prefer explicit main/primary if present
            main_idx = 0
            for i, (_, lbl) in enumerate(parsed):
                if lbl == "main":
                    main_idx = i
                    break
            main_phone = parsed[main_idx][0]
            others = [t for i, t in enumerate(parsed) if i != main_idx and normalize_phone_match(t[0]) != normalize_phone_match(main_phone)]
            if others:
                second_phone, second_label = others[0]

    # Export-style fallbacks if API didn't provide phones[]
    if not main_phone:
        main_phone = str(raw.get("Phone Number (Main)") or raw.get("phone_number") or "").strip()

    home = str(raw.get("Home") or raw.get("home") or "").strip()
    mobile = str(raw.get("Mobile") or raw.get("mobile") or "").strip()

    if not main_phone:
        main_phone = mobile or home

    for number, label in ((mobile, "mobile"), (home, "home")):
        if not number:
            continue
        if normalize_phone_match(number) == normalize_phone_match(main_phone):
            continue
        if not second_phone:
            second_phone = number
            second_label = label
            break

    return main_phone, second_phone, second_label


def normalize_existing_contact(raw: dict, index: int = 0) -> ContactRecord:
    contact_id = str(raw.get("contact_id") or raw.get("id") or raw.get("ID") or "")
    display_name = str(raw.get("display_name") or raw.get("Display Name") or "").strip()
    first_name = str(raw.get("first_name") or raw.get("First Name") or "").strip()
    last_name = str(raw.get("last_name") or raw.get("Last Name") or "").strip()
    nickname = str(raw.get("nickname") or raw.get("Nick Name") or raw.get("Nickname") or "").strip()
    email = _extract_email(raw)
    main_phone, second_phone, second_label = _extract_phones(raw)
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
        second_phone=second_phone,
        second_phone_label=second_label,
        location=location,
        account_number=account_number,
    )
    rec.norm_display_name = normalize_text(rec.display_name)
    rec.norm_email = normalize_text(rec.email)
    rec.norm_main_phone = normalize_phone_match(rec.main_phone)
    rec.norm_second_phone = normalize_phone_match(rec.second_phone)
    rec.norm_account_number = normalize_account_number(rec.account_number)
    return rec


class MatchEngine:
    def __init__(self, existing_contacts: list[ContactRecord]) -> None:
        self.existing_contacts = existing_contacts
        self.indexes = ExistingIndexes()
        self._build_indexes()

    def _build_indexes(self) -> None:
        for c in self.existing_contacts:
            _index_append(self.indexes.by_account, c.norm_account_number, c)
            _index_append(self.indexes.by_name, c.norm_display_name, c)
            _index_append(self.indexes.by_email, c.norm_email, c)
            _index_append(self.indexes.by_phone, c.norm_main_phone, c)
            _index_append(self.indexes.by_phone, c.norm_second_phone, c)

    def related_candidates(self, incoming: ContactRecord) -> list[ContactRecord]:
        found: dict[str, ContactRecord] = {}
        for key, index in (
            (incoming.norm_display_name, self.indexes.by_name),
            (incoming.norm_email, self.indexes.by_email),
            (incoming.norm_main_phone, self.indexes.by_phone),
            (incoming.norm_second_phone, self.indexes.by_phone),
        ):
            if not key:
                continue
            for c in index.get(key, []):
                if c.contact_id:
                    found[c.contact_id] = c
        return list(found.values())

    def decide(
        self,
        incoming: ContactRecord,
        dummy_keywords: Iterable[str],
        duplicate_excel_accounts: set[str] | None = None,
    ) -> MatchDecision:
        duplicate_excel_accounts = duplicate_excel_accounts or set()

        if is_dummy_contact(incoming, dummy_keywords):
            return MatchDecision(action="skip", reason="dummy_keyword_match")

        if not incoming.norm_account_number:
            # Safest behavior: do not auto-match or auto-create without the unique key.
            related = self.related_candidates(incoming)
            reason = "missing_account_number"
            if related:
                reason = "missing_account_number_related_contact_found"
            return MatchDecision(action="skip", reason=reason, candidates=related)

        if incoming.norm_account_number in duplicate_excel_accounts:
            return MatchDecision(action="conflict", reason="duplicate_account_number_in_excel")

        acct_matches = self.indexes.by_account.get(incoming.norm_account_number, [])
        if len(acct_matches) == 1:
            return MatchDecision(action="update", reason="match_account_number", existing=acct_matches[0])
        if len(acct_matches) > 1:
            return MatchDecision(action="conflict", reason="duplicate_account_number_in_zoom", candidates=acct_matches)

        related = self.related_candidates(incoming)
        if related:
            if len(related) == 1:
                return MatchDecision(
                    action="conflict",
                    reason="soft_conflict_name_or_email_match_account_mismatch",
                    candidates=related,
                )
            return MatchDecision(
                action="conflict",
                reason="soft_conflict_multiple_related_contacts_account_mismatch",
                candidates=related,
            )

        return MatchDecision(action="create", reason="no_account_match")
