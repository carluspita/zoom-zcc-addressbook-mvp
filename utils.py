from __future__ import annotations

import re
from typing import Iterable


def clean_str(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, float):
        if value != value:  # NaN
            return ""
        if value.is_integer():
            return str(int(value))
    text = str(value)
    if text.lower() in {"nan", "none"}:
        return ""
    return text.strip()


def normalize_text(value: object) -> str:
    text = clean_str(value).lower()
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def normalize_account_number(value: object) -> str:
    # Reuses text normalization approach as requested.
    return normalize_text(value)


def normalize_phone(value: object) -> str:
    """Keep only digits."""
    text = clean_str(value)
    return re.sub(r"\D+", "", text)


def normalize_phone_match(value: object) -> str:
    digits = normalize_phone(value)
    if len(digits) == 11 and digits.startswith("1"):
        return digits[1:]
    return digits


def format_phone_for_zoom(value: object) -> str:
    raw = clean_str(value)
    if not raw:
        return ""
    digits = normalize_phone(raw)
    if not digits:
        return ""
    if len(digits) == 10:
        return f"+1{digits}"
    if len(digits) == 11 and digits.startswith("1"):
        return f"+{digits}"
    if raw.startswith("+"):
        return raw
    return raw


def normalize_phone_label(value: object, default: str = "other") -> str:
    t = normalize_text(value)
    if not t:
        return default
    if t in {"main", "primary", "default"}:
        return "main"
    if t in {"mobile", "cell", "cellphone"}:
        return "mobile"
    if t in {"home"}:
        return "home"
    if t in {"work", "office", "business"}:
        return "work"
    return "other"


def build_display_name(
    first_name: str,
    last_name: str,
    nickname: str = "",
    fallback_email: str = "",
    fallback_phone: str = "",
) -> str:
    first = clean_str(first_name)
    last = clean_str(last_name)
    nick = clean_str(nickname)

    parts: list[str] = []
    if first:
        parts.append(first)
    if nick:
        parts.append(f'"{nick}"')
    if last:
        parts.append(last)

    display = " ".join(parts).strip()
    if display:
        return display

    # Fallbacks if names are missing
    fallback_parts = [first, last]
    fallback = " ".join(p for p in fallback_parts if p).strip()
    if fallback:
        return fallback
    if nick:
        return f'"{nick}"'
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
