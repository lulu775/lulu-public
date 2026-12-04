@echo off
chcp 65001 >nul
title Lulu
powershell -NoProfile -ExecutionPolicy Bypass -File "%LOCALAPPDATA%\lulu\launch.ps1" %*
echo.
pause
