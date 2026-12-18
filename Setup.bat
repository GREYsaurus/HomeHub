@echo off
setlocal
cd /d "%~dp0"
title HomeHub setup
echo.
echo  === HomeHub setup ===
echo.

set "PY="
py -3.12 --version >nul 2>&1 && set "PY=py -3.12"
if not defined PY py -3.13 --version >nul 2>&1 && set "PY=py -3.13"
if not defined PY py -3.11 --version >nul 2>&1 && set "PY=py -3.11"

if not defined PY (
  echo Python 3.12 was not found. Installing it with winget...
  winget install -e --id Python.Python.3.12 --accept-source-agreements --accept-package-agreements
  if errorlevel 1 (
    echo.
    echo Could not install Python automatically.
    echo Please install Python 3.12 from https://www.python.org/downloads/ and run Setup.bat again.
    pause
    exit /b 1
  )
  set "PY=py -3.12"
)

echo Using: %PY%
if not exist ".venv\Scripts\python.exe" (
  echo Creating a private Python environment for HomeHub...
  %PY% -m venv .venv || goto :fail
)

echo Installing HomeHub's parts (this takes a minute the first time)...
".venv\Scripts\python.exe" -m pip install --upgrade pip >nul
".venv\Scripts\python.exe" -m pip install -r requirements.txt || goto :fail

echo Creating a desktop shortcut...
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$s=(New-Object -ComObject WScript.Shell).CreateShortcut([Environment]::GetFolderPath('Desktop')+'\HomeHub.lnk');" ^
  "$s.TargetPath='%~dp0.venv\Scripts\pythonw.exe';$s.Arguments='-m homehub';$s.WorkingDirectory='%~dp0';" ^
  "$s.IconLocation='%~dp0homehub\web\homehub.ico,0';$s.Description='HomeHub smart home control';$s.Save()"

echo.
echo  Done! Open HomeHub from the desktop shortcut, or double-click HomeHub.bat.
echo  To try it with fake devices first, double-click HomeHub-Demo.bat.
echo.
pause
exit /b 0

:fail
echo.
echo Setup hit an error (see above). Fix it and run Setup.bat again.
pause
exit /b 1
