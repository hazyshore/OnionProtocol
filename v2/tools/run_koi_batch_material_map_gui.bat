@echo off
setlocal
cd /d "%~dp0\.."
python tools\koi_batch_material_map_gui.py
if errorlevel 1 pause
