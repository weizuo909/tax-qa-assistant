@echo off
chcp 65001 >nul
cd /d "%~dp0"
title 税务知识问答助手
echo 正在打开税务知识问答助手...
if exist "发布\税务知识问答助手.exe" (
  start "" "发布\税务知识问答助手.exe"
  exit /b 0
)
py -3 "app\launcher.py"
if errorlevel 1 python "app\launcher.py"
