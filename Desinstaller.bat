@echo off
rem Supprime les raccourcis "English Coach". Vos donnees de progression sont conservees.
chcp 65001 >nul
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0tools\install.ps1" -Uninstall
echo.
pause
