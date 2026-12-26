@echo off
where ollama >nul 2>&1
if errorlevel 1 (
 echo Please install Ollama from https://ollama.com/download/windows and open it first.
 pause
 exit /b 1
)
ollama pull qwen2.5:3b
pause
