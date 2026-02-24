# Zoom ZCC Address Book MVP (Windows-friendly)

Python desktop app (Tkinter) to manage **Zoom Contact Center Address Book contacts** using an Excel file.

## What it does
- Reads contacts from Excel
- Pulls existing contacts from a selected Zoom Contact Center address book
- Builds a **preview** (no changes applied yet)
- Uses **Account Number** as the **only auto-match key** for Create vs Update
- Creates new contacts / updates existing contacts (Excel data wins)
- Flags soft conflicts for manual review (name/email/phone related but account mismatch)
- Skips dummy/test contacts and rows missing Account Number (safe behavior)
- Supports optional second phone + label/type if columns exist
- Deletes contacts by keyword from the selected address book
- Generates CSV logs/reports under `logs/`

## Auth (Server-to-Server OAuth)
Use environment variables in a local `.env` file (do not commit):

- `ZOOM_ACCOUNT_ID`
- `ZOOM_CLIENT_ID`
- `ZOOM_CLIENT_SECRET`

## Quick start
```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env
python app.py
```

## MVP workflow (recommended)
1. Refresh address books
2. Select Excel file and address book
3. Leave **Dry Run** enabled
4. Click **Update Address Book (Build Preview)**
5. Review preview grid
6. Resolve/skip conflicts in the right-side Conflict Review panel
7. Click **Apply Preview** (still dry run if checkbox enabled)
8. Uncheck Dry Run and apply for real

## Excel mapping (current assumptions)
Primary columns (sample file):
- `Account Number` (required for auto-match)
- `FirstName`
- `LastName`
- `NickName` (optional, used in display name formatting)
- `Email`
- `MobilePhone`
- `HomePhone`
- `Location of Most Recent Visit`

Optional second phone support (if any of these exist):
- Number: `SecondPhone`, `SecondaryPhone`, `Phone2`, `AltPhone`, `AlternatePhone`, `OtherPhone`, `WorkPhone`
- Label/type: `SecondPhoneLabel`, `SecondPhoneType`, `Phone2Label`, `Phone2Type`, `AltPhoneLabel`, `OtherPhoneLabel`, `WorkPhoneLabel`

## Display Name rule
- If nickname exists: `FirstName "NickName" LastName`
- Otherwise: `FirstName LastName`
- Trims whitespace and avoids double spaces

## Packaging as EXE (PyInstaller)
```bash
pyinstaller --noconfirm --onefile --windowed --name zcc-addressbook-mvp app.py
```

## Security note
If your Zoom client secret was ever exposed in a chat, screenshot, or repo history, **rotate it immediately** in Zoom Marketplace / App Credentials and update your local `.env`.
