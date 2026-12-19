@echo off
setlocal
title TORC
rem Double-click this file to start the Options Analyst dashboard.
rem The first run sets everything up (a few minutes). After that it starts in seconds.

cd /d "%~dp0"

set "VENV_PY=.venv\Scripts\python.exe"

rem Get the newest version from GitHub before starting. Your .env keys and the var folder
rem (database, journal, pods) are never touched. The update command must stay on ONE line: the update
rem can replace this very file, and Windows reads a .bat file one line at a time, so the
rem fresh copy is started from the top straight away and this old copy stops there.
if "%~1"=="--updated" goto after_update
if not exist "%VENV_PY%" goto after_update
"%VENV_PY%" -m options_analyst.updater & cmd /c call "%~f0" --updated & exit /b
:after_update

if not exist "%VENV_PY%" goto setup
fc /b pyproject.toml .venv\installed-pyproject.toml >nul 2>&1
if errorlevel 1 goto install
goto run

:setup
echo.
echo First-time setup: this takes a few minutes. Please wait...
echo.
set "BASE_PY="
rem The "py" command comes with Python from python.org. Its output is left visible because
rem the newer Python install manager may download Python here and ask a yes/no question.
where py >nul 2>&1
if errorlevel 1 goto try_python
py -3 -c "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)"
if not errorlevel 1 set "BASE_PY=py -3"
if defined BASE_PY goto make_venv
:try_python
python -c "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)" >nul 2>&1
if not errorlevel 1 set "BASE_PY=python"
if defined BASE_PY goto make_venv
echo.
echo  Python 3.11 or newer was not found on this computer.
echo.
echo  1. Go to https://www.python.org/downloads/ and click the big yellow Download button.
echo  2. Run the installer and accept the defaults. If it shows an "Add python.exe to PATH"
echo     box, tick it. If it asks a yes/no question, answer yes.
echo  3. When it has finished, double-click this file again.
echo.
start "" https://www.python.org/downloads/
pause
exit /b 1

:make_venv
%BASE_PY% -m venv .venv
if errorlevel 1 goto failed

:install
echo Installing the app's building blocks. This needs an internet connection...
"%VENV_PY%" -m pip install --upgrade pip >nul 2>&1
"%VENV_PY%" -m pip install -e .
if errorlevel 1 goto failed
copy /y pyproject.toml .venv\installed-pyproject.toml >nul
echo.
echo Setup finished.
echo.

:run
"%VENV_PY%" -m options_analyst.launch
if errorlevel 1 goto crashed
exit /b 0

:failed
echo.
echo  Setup did not finish. Check your internet connection, then double-click this file again.
echo  If it keeps failing, delete the ".venv" folder inside this folder and try once more.
echo.
pause
exit /b 1

:crashed
echo.
echo  The app stopped because of an error (see the messages above).
echo.
pause
exit /b 1
