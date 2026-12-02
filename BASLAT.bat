@echo off
setlocal
cd /d "%~dp0"

echo ================================================
echo       FAKTURA VERIFY - SaaS platformasi
echo ================================================

where py >nul 2>nul
if %errorlevel%==0 (
    set "PY=py -3"
) else (
    where python >nul 2>nul
    if errorlevel 1 (
        echo Python tapilmadi. Python 3.10+ qurasdirin ve PATH-e elave edin.
        pause
        exit /b 1
    )
    set "PY=python"
)

if not exist ".venv\Scripts\python.exe" (
    echo Virtual muhit yaradilir...
    %PY% -m venv .venv
    if errorlevel 1 goto :error
)

if not exist ".venv\installed-v5.txt" (
    echo Lazimi Python paketleri qurasdirilir. Ilk ise salmada internet lazimdir...
    .venv\Scripts\python.exe -m pip install --upgrade pip
    if errorlevel 1 goto :error
    .venv\Scripts\python.exe -m pip install -r requirements.txt
    if errorlevel 1 goto :error
    echo installed>".venv\installed-v5.txt"
)

.venv\Scripts\python.exe run.py
if errorlevel 1 goto :error
exit /b 0

:error
echo.
echo Baslatma zamani xeta bas verdi. Yuxaridaki xeta mesajini yoxlayin.
pause
exit /b 1
