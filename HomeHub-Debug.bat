@echo off
cd /d "%~dp0"
rem Runs HomeHub with a console window so you can see errors.
".venv\Scripts\python.exe" -m homehub %*
pause
