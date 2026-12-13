@echo off
cd /d "%~dp0"
python -m pip install --quiet psutil
python device_monitor.py
