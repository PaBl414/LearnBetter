@echo off
setlocal
pushd "%~dp0installer" || exit /b 1
if /i "%~1"=="rollback" (
  "%~dp0installer\runtime\python.exe" -E -s -B -X utf8 -m desktop.release_cli rollback "%~dp0."
) else (
  "%~dp0installer\runtime\python.exe" -E -s -B -X utf8 -m desktop.release_cli update "%~dp0." %*
)
set "LB_RESULT=%errorlevel%"
popd
if "%~1"=="" pause
exit /b %LB_RESULT%
