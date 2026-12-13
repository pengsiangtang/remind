@echo off
setlocal
"%~dp0.venv\Scripts\python.exe" "%~dp0cli.py" %*
exit /b %errorlevel%
