@echo off
REM Run the tool directly with Python (for testing before building the .exe)
cd /d "%~dp0"
python -m pip install -r requirements.txt
python mangrove_gui.py
