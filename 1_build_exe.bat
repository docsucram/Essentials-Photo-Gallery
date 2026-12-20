@echo off
REM Essentials Photo Gallery — local build/packaging script
setlocal
cd /d "%~dp0"

echo =======================================================
echo  Step 1: Building Essentials Photo Gallery (PyInstaller)
echo =======================================================

set "PYTHON_EXE="

REM 1. Prefer project virtualenv if present
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" -c "import PyInstaller" >nul 2>&1
    if not errorlevel 1 (
        set "PYTHON_EXE=.venv\Scripts\python.exe"
        goto :run_build
    )
)

REM 2. Try python on PATH (must have PyInstaller, skips WindowsApps stub)
where python >nul 2>&1
if not errorlevel 1 (
    python -c "import PyInstaller" >nul 2>&1
    if not errorlevel 1 (
        set "PYTHON_EXE=python"
        goto :run_build
    )
)

REM 3. Try the py launcher
where py >nul 2>&1
if not errorlevel 1 (
    py -3 -c "import PyInstaller" >nul 2>&1
    if not errorlevel 1 (
        set "PYTHON_EXE=py -3"
        goto :run_build
    )
)

REM 4. Check common Windows Python install locations
for %%P in (
    "C:\Python314\python.exe"
    "C:\Python313\python.exe"
    "C:\Python312\python.exe"
    "C:\Python311\python.exe"
    "%LOCALAPPDATA%\Programs\Python\Python314\python.exe"
    "%LOCALAPPDATA%\Programs\Python\Python313\python.exe"
    "%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
    "%LOCALAPPDATA%\Programs\Python\Python311\python.exe"
    "C:\Program Files\Python314\python.exe"
    "C:\Program Files\Python313\python.exe"
    "C:\Program Files\Python312\python.exe"
    "C:\Program Files\Python311\python.exe"
) do (
    if exist %%P (
        %%P -c "import PyInstaller" >nul 2>&1
        if not errorlevel 1 (
            set "PYTHON_EXE=%%~P"
            goto :run_build
        )
    )
)

echo [ERROR] Could not find a Python interpreter with PyInstaller installed.
echo Checked: .venv, PATH (python / py -3), C:\Python31x, %%LOCALAPPDATA%%\Programs\Python, C:\Program Files\Python31x.
echo.
pause
exit /b 1

:run_build
echo Using Python: %PYTHON_EXE%
echo.
if "%PYTHON_EXE%"=="py -3" (
    py -3 build_exe.py
) else (
    "%PYTHON_EXE%" build_exe.py
)
if %ERRORLEVEL% neq 0 (
    echo.
    echo [ERROR] PyInstaller build failed with error code %ERRORLEVEL%.
    pause
    exit /b %ERRORLEVEL%
)

echo.
echo [SUCCESS] Standalone build ready in dist\EssentialsPhotoGallery\
echo.
pause
