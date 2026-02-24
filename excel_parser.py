from __future__ import annotations

from pathlib import Path
from typing import Iterable

import pandas as pd

from models import ContactRecord
from utils import clean_str, join_display_name, normalize_phone, normalize_text


EXPECTED_COLUMNS = {
    "Account Number",
    "Archived",
    "FirstName",
    "LastName",
    "NickName",
    "Email",
    "MobilePhone",
    "HomePhone",
    "Location of Most Recent Visit",
}


def _safe_col(row: pd.Series, col: str) -> str:
    if col not in row.index:
        return ""
    return clean_str(row.get(col, ""))


def parse_excel_contacts(excel_path: str | Path) -> list[ContactRecord]:
    path = Path(excel_path)
    if not path.exists():
        raise FileNotFoundError(f"Excel file not found: {path}")

    df = pd.read_excel(path, engine="openpyxl")
    # Keep all columns; we'll only map known ones.
    records: list[ContactRecord] = []

    for idx, row in df.iterrows():
        first_name = _safe_col(row, "FirstName")
        last_name = _safe_col(row, "LastName")
        nickname = _safe_col(row, "NickName")
        email = _safe_col(row, "Email")
        main_phone = _safe_col(row, "MobilePhone") or _safe_col(row, "HomePhone")
        home_phone = _safe_col(row, "HomePhone")
        location = _safe_col(row, "Location of Most Recent Visit")
        account_number = _safe_col(row, "Account Number")

        # Skip completely empty rows.
        if not any([first_name, last_name, nickname, email, main_phone, home_phone, location, account_number]):
            continue

        display_name = join_display_name(
            first_name=first_name,
            last_name=last_name,
            nickname=nickname,
            fallback_email=email,
            fallback_phone=main_phone or home_phone,
        )

        rec = ContactRecord(
            source_row=int(idx) + 2,  # Excel rows are 1-based + header
            display_name=display_name,
            first_name=first_name,
            last_name=last_name,
            nickname=nickname,
            email=email,
            main_phone=main_phone,
            home_phone=home_phone,
            location=location,
            account_number=account_number,
        )
        rec.norm_display_name = normalize_text(rec.display_name)
        rec.norm_email = normalize_text(rec.email)
        rec.norm_main_phone = normalize_phone(rec.main_phone)
        records.append(rec)

    return records


def infer_mapping_summary() -> dict[str, str]:
    """
    Human-readable mapping used by the MVP.
    """
    return {
        "Excel.FirstName": "Zoom first_name",
        "Excel.LastName": "Zoom last_name",
        "Excel.NickName": "Used for dummy filtering and display_name fallback",
        "Excel.Email": "Zoom email",
        "Excel.MobilePhone": "Zoom phone_numbers[0] (main)",
        "Excel.HomePhone": "Fallback if MobilePhone empty (and stored in logs)",
        "Excel.Location of Most Recent Visit": "Zoom location (if accepted by endpoint)",
        "Excel.Account Number": "Zoom account_number (if accepted by endpoint)",
        "Excel.Display Name (derived)": "first_name + last_name, else nickname/email/phone",
    }
