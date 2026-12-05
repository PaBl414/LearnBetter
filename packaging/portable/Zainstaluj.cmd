@echo off
setlocal
pushd "%~dp0" || exit /b 1
"%~dp0runtime\python.exe" -E -s -B -X utf8 -m desktop.release_cli install %*
set "LB_RESULT=%errorlevel%"
popd
if "%~1"=="" pause
exit /b %LB_RESULT%
