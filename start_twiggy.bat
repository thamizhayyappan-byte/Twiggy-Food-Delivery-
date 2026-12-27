@echo off
cd /d "%~dp0"
echo Starting Twiggy + Genie server on http://127.0.0.1:8000 ...
start "" /b cmd /c "timeout /t 3 /nobreak >nul & start http://127.0.0.1:8000"
python -m uvicorn backend.app:app --host 127.0.0.1 --port 8000
pause
