@echo off
pip install pyinstaller -r requirements.txt
pyinstaller --onefile --noconsole --name Companion --collect-all webview --collect-all pythonnet --collect-all clr_loader --hidden-import clr --hidden-import pystray._win32 companion.py
if exist "..\private" copy /y dist\Companion.exe "..\private\Companion.exe"
pause
