@echo off
REM FAKTURA VERIFY agent - run engine tests on Windows
cd /d "%~dp0\.."
where py >nul 2>nul
if %errorlevel%==0 (set PY=py) else (set PY=python)
%PY% -m pip install -r requirements.txt
%PY% -m faktura_core validate-schema --schema self
%PY% -m pytest -q
pause
