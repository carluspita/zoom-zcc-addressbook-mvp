@echo off
REM Build Windows executable with PyInstaller
pyinstaller --noconfirm --onefile --windowed --name ZoomZCCAddressBookMVP app.py
echo Build complete. Check dist\ZoomZCCAddressBookMVP.exe
pause
