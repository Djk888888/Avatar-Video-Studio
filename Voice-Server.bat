@echo off
cd /d "%~dp0"
if not exist runtime\python.exe goto missing
if not exist api_v2.py goto missing
runtime\python.exe api_v2.py -a 127.0.0.1 -p 9880
pause
exit /b
:missing
echo Copy Voice-Server.bat into the GPT-SoVITS folder containing api_v2.py and runtime.
pause
