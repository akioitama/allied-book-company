@echo off
REM Keep the cover-import bulk run alive across restarts.
REM Double-click this file (or add a shortcut to it in shell:startup) to bring the
REM API back up after a reboot; on boot the API resumes the auto-start job from its
REM first Pending row (see docs/amazon-cover-import.md, section 7b).
cd /d "%~dp0..\backend"
if not exist "..\logs" mkdir "..\logs"
start "allied-api" /min .venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000 ^
  --log-level info ^
  1>>"..\logs\api.out.log" 2>>"..\logs\api.err.log"
echo Allied cover-import API started on http://127.0.0.1:8000
echo Dashboard: run "npm run dev" in frontend\ then open http://localhost:3000/admin/cover-import
