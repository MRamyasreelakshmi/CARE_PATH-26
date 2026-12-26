@echo off
cd /d "%~dp0"
set PY=python
where python >nul 2>nul || set PY=py
if not exist "data\carepath.db" (
    echo Seeding CarePath SQLite database...
    "%PY%" backend\db.py
)
echo Starting CarePath at http://127.0.0.1:8000 ...
start "" "http://127.0.0.1:8000"
"%PY%" -m uvicorn main:app --app-dir backend --host 127.0.0.1 --port 8000
