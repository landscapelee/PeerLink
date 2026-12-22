@echo off
setlocal
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (
  ".venv\Scripts\python.exe" -I -B build.py %*
) else (
  python -I -B build.py %*
)
exit /b %errorlevel%
