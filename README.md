# Zoom Contact Center Address Book MVP (Desktop GUI)

Windows-friendly Python MVP to manage Zoom Contact Center address book contacts from an Excel file.

## What it does
- Read contacts from Excel (`.xlsx`)
- Load Zoom Contact Center address books into a dropdown
- Pull existing contacts from the selected address book
- Create missing contacts
- Update matching contacts (Excel values take precedence for non-empty fields)
- Skip dummy/test contacts by keyword
- Delete contacts by keyword (with Dry Run support)
- Generate CSV logs for every run

## Tech stack
- Python
- Tkinter GUI
- `pandas` + `openpyxl`
- `requests`
- `python-dotenv`

## Setup
1. Create and activate a virtual environment
2. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```
3. Copy `.env.example` to `.env` and fill in your Zoom Server-to-Server OAuth credentials:
   - `ZOOM_ACCOUNT_ID`
   - `ZOOM_CLIENT_ID`
   - `ZOOM_CLIENT_SECRET`

### Security note
If the Zoom client secret was previously exposed, **rotate it immediately** in the Zoom Marketplace app credentials and update `.env`.

## Run
```bash
python app.py
```

## GUI usage
1. Click **Refresh Address Books** (loads collections/units + address books)
2. Select the target address book
3. Select the Excel file
4. Edit dummy/test keywords if needed (e.g. `test, duplicate`)
5. Keep **Dry Run** ON for first validation
6. Click **Update Address Book**
7. Review counters + CSV report in `logs/`
8. If good, uncheck Dry Run and run again

### Delete by keyword
- Enter one or more keywords in the same keyword field
- Click **Delete Contacts by Keyword**
- Use Dry Run first

## Excel field mapping (MVP)
This MVP maps these Excel columns:
- `FirstName` -> `first_name`
- `LastName` -> `last_name`
- `NickName` -> display fallback + dummy filtering only
- `Email` -> `email`
- `MobilePhone` -> main phone
- `HomePhone` -> fallback if `MobilePhone` empty
- `Location of Most Recent Visit` -> `location` (optional)
- `Account Number` -> `account_number` (optional)

Display Name is derived as:
1. `FirstName + LastName`
2. else `NickName`
3. else `Email`
4. else phone

## Matching logic
Normalization is applied to:
- Display Name (trim/lower/collapse spaces)
- Email (trim/lower)
- Main phone (digits only)

Decision order:
1. Match by Display Name
2. Else match by Email
3. Else match by Main phone

If matched -> update  
If no match -> create

## Notes / limitations (MVP)
- Uses only the main phone for API payloads to keep schema simple and reliable.
- `location` and `account_number` are sent as optional fields. If your tenant rejects them, the app retries with a minimal payload automatically.
- Address book API schemas may evolve. Endpoint paths/methods are based on Zoom Contact Center official docs/Postman docs.

## Logs
Each run writes a CSV report under `logs/`:
- `sync_YYYYMMDD_HHMMSS.csv`
- `delete_YYYYMMDD_HHMMSS.csv`

## Unit tests
```bash
python -m unittest discover -s tests -v
```

## Build Windows EXE (PyInstaller)
### Quick command
```bash
pyinstaller --noconfirm --onefile --windowed --name ZoomZCCAddressBookMVP app.py
```

### Alternative (batch script)
Use `build_exe.bat`.
