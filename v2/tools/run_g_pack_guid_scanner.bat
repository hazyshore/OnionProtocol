@echo off
setlocal
cd /d "%~dp0.."
python "tools\g_pack_guid_scanner.py"
endlocal
