@echo off
title MealMate Cashier Print Agent
cd /d "%~dp0"
if not exist config.json (
  echo Copy config.example.json to config.json and edit it first.
  pause
  exit /b 1
)
python agent.py
pause
