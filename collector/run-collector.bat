@echo off
rem Runs the price collector in this folder and keeps the window open so the result can be read.
cd /d "%~dp0"
python price_collector.py %*
echo.
pause
