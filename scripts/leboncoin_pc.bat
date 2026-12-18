@echo off
rem Launched by clicking "Run Leboncoin now" on the desk page (a registered logement-leboncoin:// URL handler,
rem set up once). Logs to leboncoin_pc.log so a run is verifiable afterward, not just trusted by eye, and also
rem prints it to the console right away since you're watching this one live.
cd /d "%~dp0.."
title Logement: Leboncoin (this PC)
"%~dp0..\.venv\Scripts\python.exe" "%~dp0leboncoin_pc.py" > "%~dp0..\leboncoin_pc.log" 2>&1
type "%~dp0..\leboncoin_pc.log"
echo.
echo ---- done, press any key to close ----
pause >nul
