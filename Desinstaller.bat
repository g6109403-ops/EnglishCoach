@echo off
rem Supprime English Coach et ses raccourcis. Vos donnees de progression sont conservees.
chcp 65001 >nul
rem Bloc unique, lu en entier avant execution : ce fichier peut etre supprime par la desinstallation.
(
  cd /d "%TEMP%"
  powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0tools\install.ps1" -Uninstall
  echo.
  pause
  exit /b
)
