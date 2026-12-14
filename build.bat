@echo off
pip install pyinstaller
pyinstaller --onefile --noconsole --name Companion companion.py
if exist "..\private" copy /y dist\Companion.exe "..\private\Companion.exe"
echo.
echo Done. Exe copied to the private folder.
pause
