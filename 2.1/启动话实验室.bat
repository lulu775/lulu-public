@echo off
chcp 65001 >nul
cd /d %~dp0
echo 启动话系统网页实验室...
python webui.py
pause
