@echo off
chcp 65001 >nul
cd /d "%~dp0"
if exist "dist\LiDuRoadPlan\LiDuRoadPlan.exe" (
    start "" "dist\LiDuRoadPlan\LiDuRoadPlan.exe"
) else (
    python desktop_app.py
)
