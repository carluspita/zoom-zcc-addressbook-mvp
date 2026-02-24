from __future__ import annotations

from pathlib import Path

import pandas as pd

from models import ContactRecord
from utils import (
    build_display_name,
    clean_str,
    normalize_account_number,
    normalize_phone_match,
    normalize_phone_label,
    normalize_text,
)


PRIMARY_COLUMNS = {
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

SECOND_PHONE_CANDIDATE_COLUMNS = [
    "SecondPhone",
    "SecondaryPhone",
    "Phone2",
    "AltPhone",
    "AlternatePhone",
    "OtherPhone",
    "WorkPhone",
]
SECOND_PHONE_LABEL_CANDIDATE_COLUMNS = [
    "SecondPhoneLabel",
    "SecondPhoneType",
    "Phone2Label",
    "Phone2Type",
    "AltPhoneLabel",
    "OtherPhoneLabel",
    "WorkPhoneLabel",
]


def _safe_col(row: pd.Series, col: str) -> str:
    if col not in row.index:
        return ""
    return clean_str(row.get(col, ""))


def _first_existing_col(row: pd.Series, names: list[str]) -> tuple[str, str]:
    for name in names:
        if name in row.index:
            value = clean_str(row.get(name, ""))
            if value:
                return name, value
    return "", ""


def parse_excel_contacts(excel_path: str | Path) -> list[ContactRecord]:
    path = Path(excel_path)
    if not path.exists():
        raise FileNotFoundError(f"Excel file not found: {path}")

    df = pd.read_excel(path, engine="openpyxl", dtype=str)
    records: list[ContactRecord] = []

    for idx, row in df.iterrows():
        first_name = _safe_col(row, "FirstName")
        last_name = _safe_col(row, "LastName")
        nickname = _safe_col(row, "NickName")
        email = _safe_col(row, "Email")
        mobile_phone = _safe_col(row, "MobilePhone")
        home_phone = _safe_col(row, "HomePhone")
        main_phone = mobile_phone or home_phone
        location = _safe_col(row, "Location of Most Recent Visit")
        account_number = _safe_col(row, "Account Number")

        second_col, second_phone = _first_existing_col(row, SECOND_PHONE_CANDIDATE_COLUMNS)
        second_phone_label = ""
        if second_phone:
            _, explicit_label = _first_existing_col(row, SECOND_PHONE_LABEL_CANDIDATE_COLUMNS)
            if explicit_label:
                second_phone_label = normalize_phone_label(explicit_label)
            elif second_col == "WorkPhone":
                second_phone_label = "work"
            else:
                second_phone_label = "other"

            # Avoid duplicating main phone.
            if normalize_phone_match(second_phone) == normalize_phone_match(main_phone):
                second_phone = ""
                second_phone_label = ""

        if not any([first_name, last_name, nickname, email, main_phone, home_phone, second_phone, location, account_number]):
            continue

        display_name = build_display_name(
            first_name=first_name,
            last_name=last_name,
            nickname=nickname,
            fallback_email=email,
            fallback_phone=main_phone or home_phone or second_phone,
        )

        rec = ContactRecord(
            source_row=int(idx) + 2,
            display_name=display_name,
            first_name=first_name,
            last_name=last_name,
            nickname=nickname,
            email=email,
            main_phone=main_phone,
            home_phone=home_phone,
            second_phone=second_phone,
            second_phone_label=second_phone_label,
            location=location,
            account_number=account_number,
        )
        rec.norm_display_name = normalize_text(rec.display_name)
        rec.norm_email = normalize_text(rec.email)
        rec.norm_main_phone = normalize_phone_match(rec.main_phone)
        rec.norm_second_phone = normalize_phone_match(rec.second_phone)
        rec.norm_account_number = normalize_account_number(rec.account_number)
        records.append(rec)

    return records


def infer_mapping_summary() -> dict[str, str]:
    return {
        "Excel.Account Number": "Zoom account_number (PRIMARY match key)",
        "Excel.FirstName": "Zoom first_name",
        "Excel.LastName": "Zoom last_name",
        "Excel.NickName": 'Included in display_name as First "Nick" Last',
        "Excel.Email": "Zoom email",
        "Excel.MobilePhone": "Zoom main phone (preferred)",
        "Excel.HomePhone": "Fallback main phone if MobilePhone empty",
        "Excel.SecondPhone/Phone2/...": "Zoom second phone (optional, if column exists)",
        "Excel.SecondPhoneLabel/Phone2Type/...": "Second phone label/type (optional)",
        "Excel.Location of Most Recent Visit": "Zoom location (optional)",
    }
