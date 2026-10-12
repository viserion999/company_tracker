@echo off
cd /d "%~dp0"
if exist .venv\Scripts\pythonw.exe (
  start "" .venv\Scripts\pythonw.exe -m tracker.main
) else (
  start "" pythonw -m tracker.main
)
