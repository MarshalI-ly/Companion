@echo off
pip install pyinstaller -r requirements.txt
pyinstaller --onefile --noconsole --name MarshallAi --icon icon.ico --add-data "icon.ico;." --collect-all webview --collect-all pythonnet --collect-all clr_loader --hidden-import clr --hidden-import pystray._win32 companion.py
if exist "..\private" copy /y dist\MarshallAi.exe "..\private\MarshallAi.exe"
pause
