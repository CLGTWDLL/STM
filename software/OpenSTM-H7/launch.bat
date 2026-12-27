@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

set "VENV_PY=.venv\Scripts\python.exe"

if not exist "%VENV_PY%" (
    echo [OpenSTM-H7] First-time setup: creating Python virtual environment...
    where py >nul 2>nul
    if %errorlevel%==0 (
        py -3 -m venv .venv
    ) else (
        where python >nul 2>nul
        if %errorlevel%==0 (
            python -m venv .venv
        ) else (
            echo [Error] Python 3 not found. Please install Python 3.10+ from https://www.python.org/downloads/
            echo         and make sure "Add python.exe to PATH" is checked.
            pause
            exit /b 1
        )
    )
    if not exist "%VENV_PY%" (
        echo [Error] Failed to create virtual environment .venv.
        pause
        exit /b 1
    )
)

"%VENV_PY%" -c "import PySide6, pyqtgraph, serial, numpy, PIL" >nul 2>nul
if errorlevel 1 (
    echo [OpenSTM-H7] Installing required packages from requirements.txt...
    "%VENV_PY%" -m pip install --upgrade pip
    "%VENV_PY%" -m pip install -r requirements.txt
    if errorlevel 1 (
        echo [Error] Failed to install dependencies. Please check your network connection and retry.
        pause
        exit /b 1
    )
)

echo [OpenSTM-H7] Launching GUI...
"%VENV_PY%" main.py
if errorlevel 1 (
    echo [Error] OpenSTM-H7 exited with error code %errorlevel%.
    pause
    exit /b %errorlevel%
)
