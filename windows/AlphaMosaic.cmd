@echo off
setlocal EnableExtensions DisableDelayedExpansion
set "VIRTUAL_ENV="
set "CONDA_PREFIX="
set "PYTHONHOME="
set "PYTHONPATH="
rem Ignore unrelated project selection only in this child process.
rem Preserve offline, network, certificate, cache and interpreter storage policy.
for %%K in (PROJECT PROJECT_ENVIRONMENT WORKING_DIRECTORY CONFIG_FILE ENV_FILE PYTHON PYTHON_PREFERENCE LOCKED FROZEN REQUIRE_VIRTUALENV NO_CONFIG NO_ENV_FILE NO_PROJECT WITH WITH_EDITABLE WITH_REQUIREMENTS ACTIVE NO_SYNC TARGET PREFIX NO_VERIFY_HASHES) do set "UV_%%K="
set "AM_UV="
for %%I in (uv.exe) do set "AM_UV=%%~$PATH:I"
if not defined AM_UV goto missing
if /I "%~1"=="--offline" set "UV_OFFLINE=1"
"%AM_UV%" run --quiet --no-project --no-config --no-env-file --python 3.12 python -I -X utf8 "%~dp0launcher.py" %*
set "AM_RESULT=%ERRORLEVEL%"
if "%AM_RESULT%"=="0" exit /b 0
echo AlphaMosaic exited with code %AM_RESULT%. See the message above. 1>&2
echo If uv cannot find Python 3.12, run uv python install 3.12 1>&2
goto failed

:missing
echo AlphaMosaic requires uv. Install with winget install --id astral-sh.uv -e 1>&2
echo Reopen the terminal or sign in again to refresh PATH. 1>&2
set "AM_RESULT=2"

:failed
if "%~1"=="" pause
exit /b %AM_RESULT%
