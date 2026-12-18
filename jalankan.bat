@echo off
title Sistem Absensi - Pelatihan TTG Robotika dan Otomasi
cd /d "%~dp0"
set PY=python
where python >nul 2>nul || set PY=py
where %PY% >nul 2>nul || (
  echo Python belum terpasang. Unduh di https://www.python.org/downloads/
  echo dan centang "Add Python to PATH" saat instalasi.
  pause
  exit /b 1
)
echo Memeriksa / menginstal pustaka yang dibutuhkan...
%PY% -m pip install -r requirements.txt --quiet --disable-pip-version-check
%PY% app.py
pause
