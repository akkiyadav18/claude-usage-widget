@echo off
REM Hides the command window so only the widget strip shows.
REM Moves to this batch file's own folder, so the widget files are found.
cd /d "%~dp0"
REM Starts the widget with pythonw (Python without a console window).
start "" pythonw widget.py
