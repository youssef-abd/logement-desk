@echo off
rem Task Scheduler entry point: runs leboncoin_pc.py with the project's own venv, logging each cycle so a
rem failure (occasional DataDome challenge, a dead git credential, Chrome not launching) is diagnosable
rem later rather than silently vanishing. Logs rotate by just keeping the last run's output, not accumulating.
cd /d "%~dp0.."
"%~dp0..\.venv\Scripts\python.exe" "%~dp0leboncoin_pc.py" >> "%~dp0..\leboncoin_pc.log" 2>&1
echo ---- %date% %time% ---- >> "%~dp0..\leboncoin_pc.log"
