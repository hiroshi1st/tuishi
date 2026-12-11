@echo off
setlocal
cd /d "%~dp0"

set "PY_BIN="

if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" -c "import textual" >nul 2>nul
    if not errorlevel 1 (
        set "PY_BIN=.venv\Scripts\python.exe"
        goto :launch
    )
)

for /f "delims=" %%P in ('where python 2^>nul') do (
    echo "%%P" | findstr /I "WindowsApps" >nul
    if errorlevel 1 (
        "%%P" -c "import textual" >nul 2>nul
        if not errorlevel 1 (
            set "PY_BIN=%%P"
            goto :launch
        )
    )
)

where py >nul 2>nul
if %errorlevel%==0 (
    py -3 -c "import textual" >nul 2>nul
    if not errorlevel 1 (
        py -3 main.py %*
        goto :done
    )
)

where python >nul 2>nul
if %errorlevel%==0 (
    python main.py %*
    goto :done
)

echo [tuishi] Python 3 not found. Install Python 3.11+ and run:
echo   pip install -r windows-requirements.txt
pause
exit /b 1

:launch
"%PY_BIN%" main.py %*

:done
if %errorlevel% neq 0 (
    echo.
    echo [tuishi] Exited with code %errorlevel%.
    echo [tuishi] If dependencies are missing, install them manually:
    echo   pip install -r windows-requirements.txt
    pause
)
