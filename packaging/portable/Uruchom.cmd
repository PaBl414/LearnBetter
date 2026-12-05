@echo off
setlocal
pushd "%~dp0" || exit /b 1
start "" "%~dp0runtime\pythonw.exe" -E -s -B -m desktop.panel --data-dir "%~dp0Dane"
popd
