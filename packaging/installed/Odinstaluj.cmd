@echo off
setlocal
pushd "%~dp0installer" || exit /b 1
"%~dp0installer\runtime\python.exe" -E -s -B -X utf8 -m desktop.release_cli uninstall "%~dp0."
set "LB_RESULT=%errorlevel%"
popd
if not "%LB_RESULT%"=="0" exit /b %LB_RESULT%
rmdir /s /q "%~dp0installer"
pause
del "%~dp0LernBetter.cmd" "%~dp0Aktualizuj.cmd" "%~f0"
