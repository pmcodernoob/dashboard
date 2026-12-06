@echo off
setlocal
if not exist "%~dp0bridge.py" goto missingfiles
if not exist "%~dp0web\index.html" goto missingfiles
if defined DASHBOARD_PYTHON goto override
where py.exe >nul 2>nul
if errorlevel 1 goto plain
py -3 -I -c "import sys; sys.exit(sys.version_info < (3, 9))" >nul 2>nul
if errorlevel 1 goto plain
py -3 -E -s "%~dp0bridge.py" %*
exit /b %errorlevel%

:plain
where python.exe >nul 2>nul
if errorlevel 1 goto missingpython
set "DASHBOARD_PYTHON=python.exe"
:override
"%DASHBOARD_PYTHON%" -I -c "import sys; sys.exit(sys.version_info < (3, 9))" >nul 2>nul
if errorlevel 1 goto missingpython
"%DASHBOARD_PYTHON%" -E -s "%~dp0bridge.py" %*
exit /b %errorlevel%

:missingfiles
echo Extract the entire Dashboard ZIP into one folder, then open this launcher.
pause
exit /b 1
:missingpython
echo Install Python 3.9 or newer from https://www.python.org/downloads/windows/
echo When setup finishes, reopen Open Dashboard.cmd.
pause
exit /b 1
