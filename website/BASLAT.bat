@echo off
setlocal
cd /d "%~dp0"
chcp 65001 >nul
for %%V in (3.12 3.11 3.13 3.14 3) do (
  py -%%V -c "import sys; sys.exit(sys.version_info < (3,11))" >nul 2>&1
  if not errorlevel 1 (
    py -%%V app.py
    if errorlevel 1 pause
    exit /b
  )
)
python -c "import sys; sys.exit(sys.version_info < (3,11))" >nul 2>&1
if not errorlevel 1 (
  python app.py
  if errorlevel 1 pause
  exit /b
)
echo Python 3.11 ve ya daha yeni versiya teleb olunur.
echo https://www.python.org/downloads/windows/
pause
