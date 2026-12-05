@echo off
setlocal
pushd "%~dp0installer" || exit /b 1
start "" "%~dp0installer\runtime\pythonw.exe" -E -s -B -m desktop.release_cli start "%~dp0."
popd
