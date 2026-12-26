@echo off
cd /d "%~dp0"
python studio.py --install
if errorlevel 1 echo Setup failed. Please check the error above.
pause
