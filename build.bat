@echo off
rem Builds dist\Verduleria\Verduleria.exe (run from this folder)
python -m PyInstaller --noconfirm --onedir --noconsole --name Verduleria --add-data "index.html;." --collect-all escpos --hidden-import win32print app.py
echo.
echo Done: dist\Verduleria\Verduleria.exe
pause
