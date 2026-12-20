@echo off
setlocal
cd /d "%~dp0"
if not exist ".runtime\python\pythonw.exe" (
  echo Please run apps\desktop_map\setup.ps1 first.
  pause
  exit /b 1
)
start "" ".runtime\python\pythonw.exe" -m apps.desktop_map.viewer %*
