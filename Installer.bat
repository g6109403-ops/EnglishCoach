@echo off
rem Cree les raccourcis "English Coach" (Bureau + menu Demarrer). Double-cliquez sur ce fichier.
chcp 65001 >nul
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0tools\install.ps1"
echo.
pause
