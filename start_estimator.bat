@echo off
rem Starts the estimator for the team. Close this window to stop it.
cd /d "%~dp0"
python run_estimator.py --share
pause
