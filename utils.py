from __future__ import annotations

import re
from typing import Iterable


def clean_str(value: object) -> str:
    if value is None:
        return ""
    text = str(value)
    if text.lower() in {"nan", "none"}:
        return ""
    return text.strip()


def normalize_text(value: object) -> str:
    text = clean_str(value).lower()
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def normalize_phone(value: object) -> str:
    """
    Keep only digits for matching.
    Examples:
      +1 (555) 123-4567 -> 15551234567
      5551234567 -> 5551234567
    """
    text = clean_str(value)
    digits = re.sub(r"\D+", "", text)
    return digits


def join_display_name(first_name: str, last_name: str, nickname: str = "", fallback_email: str = "", fallback_phone: str = "") -> str:
    base = " ".join(part for part in [clean_str(first_name), clean_str(last_name)] if part).strip()
    if base:
        return base
    if clean_str(nickname):
        return clean_str(nickname)
    if clean_str(fallback_email):
        return clean_str(fallback_email)
    return clean_str(fallback_phone)


def parse_keywords_csv(text: str) -> list[str]:
    return [normalize_text(part) for part in (text or "").split(",") if normalize_text(part)]


def contains_any_keyword(values: Iterable[str], keywords: Iterable[str]) -> bool:
    kw_list = [normalize_text(k) for k in keywords if normalize_text(k)]
    if not kw_list:
        return False
    hay = " | ".join(normalize_text(v) for v in values if normalize_text(v))
    return any(k in hay for k in kw_list)
