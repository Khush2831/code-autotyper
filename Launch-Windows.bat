@echo off
REM Double-click on Windows to launch Code Autotyper (zero pip installs required).
cd /d "%~dp0"

where py >nul 2>nul
if %ERRORLEVEL%==0 (
    py -3 app.py
    goto :end
)

where python >nul 2>nul
if %ERRORLEVEL%==0 (
    python app.py
    goto :end
)

echo Python 3 was not found. Install Python 3 from https://www.python.org/downloads/
echo (Check "Add Python to PATH" during setup.)
pause

:end
