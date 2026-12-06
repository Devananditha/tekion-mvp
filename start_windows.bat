@echo off
rem PRAVEX one-click start: installs what is missing, builds the hub once, opens the browser.
rem   start_windows.bat          start the hub
rem   start_windows.bat -Test    run the test suite once
rem   start_windows.bat -Clean   remove .venv, node_modules and the demo database
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\start_windows.ps1" %*
