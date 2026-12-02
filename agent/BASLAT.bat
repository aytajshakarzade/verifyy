@echo off
chcp 65001 >nul
title FAKTURA VERIFY
cd /d "%~dp0"

echo.
echo  ==========================================
echo   FAKTURA VERIFY - AI Invoice Processing
echo  ==========================================
echo.

REM ---- 1. Python
set PY=
where py >nul 2>nul && set PY=py -3
if not defined PY ( where python >nul 2>nul && set PY=python )
if not defined PY (
  echo [XETA] Python tapilmadi. https://www.python.org/downloads/ unvanindan Python 3.10+ qurasdirin
  echo        ve qurasdirma zamani "Add python.exe to PATH" secin.
  pause
  exit /b 1
)

REM ---- 2. Virtual environment (bir defe yaradilir)
if not exist ".venv\Scripts\python.exe" (
  echo [1/3] Virtual muhit yaradilir...
  %PY% -m venv .venv || ( echo [XETA] venv yaradila bilmedi & pause & exit /b 1 )
)
set VPY=.venv\Scripts\python.exe

REM ---- 3. Paketler (yalniz requirements.txt deyisende yeniden qurasdirilir)
set STAMP=.venv\requirements.stamp
fc /b requirements.txt %STAMP% >nul 2>nul
if errorlevel 1 (
  echo [2/3] Paketler qurasdirilir - ilk defe bir nece deqiqe ceke biler...
  %VPY% -m pip install --upgrade pip >nul
  %VPY% -m pip install -r requirements.txt || ( echo [XETA] Paketler qurasdirila bilmedi. Internet baglantisini yoxlayin. & pause & exit /b 1 )
  %VPY% -m pip install -r requirements-ocr-fallback.txt >nul 2>nul || echo [QEYD] RapidOCR qurasdirilmadi - Tesseract varsa problem deyil.
  copy /y requirements.txt %STAMP% >nul
) else (
  echo [2/3] Paketler artiq qurasdirilib.
)

REM ---- 4. Tesseract OCR (istege bagli, skan edilmis PDF-ler ucun)
if exist "C:\Program Files\Tesseract-OCR\tesseract.exe" (
  echo       OCR: Tesseract tapildi.
) else (
  echo [QEYD] Tesseract OCR tapilmadi. Metn esasli PDF-ler isleyir; skan edilmis PDF-ler ucun
  echo        README-deki "OCR qurasdirilmasi" bolmesine baxin.
)

REM ---- 5. Start
echo [3/3] Server basladilir: http://127.0.0.1:8000
echo        Dayandirmaq ucun bu pencereni baglayin ve ya Ctrl+C basin.
echo.
%VPY% -m webapp
pause
