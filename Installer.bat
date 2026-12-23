@echo off
rem Installe English Coach et cree ses raccourcis (Bureau + menu Demarrer). Double-cliquez sur ce fichier.
chcp 65001 >nul
if not exist "%~dp0tools\install.ps1" (
  echo Fichiers manquants : extrayez tout le ZIP ^(clic droit, Extraire tout^), puis relancez Installer.bat.
  pause
  exit /b 1
)
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0tools\install.ps1"
echo.
pause
