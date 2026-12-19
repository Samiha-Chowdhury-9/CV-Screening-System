@echo off
setlocal
cd /d "%~dp0"
title Data Analyst CV Demo
if not exist "runtime\python.exe" goto missing
if not exist "app\app.py" goto missing
if not exist "Test CVs\R2-024.pdf" goto missing
"runtime\python.exe" -B "app\launch.py" %*
if errorlevel 1 (
  echo.
  echo The demo stopped. See the message above for details.
  pause
)
exit /b
:missing
echo Extract the entire ZIP first, then run this launcher inside the extracted folder.
pause
exit /b 1
