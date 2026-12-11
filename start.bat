@echo off
chcp 65001 >nul
cd /d "%~dp0"
title 求职 Agent

where uv >nul 2>nul
if errorlevel 1 (
    if exist "%USERPROFILE%\.local\bin\uv.exe" (
        set "PATH=%USERPROFILE%\.local\bin;%PATH%"
    ) else (
        echo 第一次运行：正在安装 uv（Python 包管理工具，会顺带装好 Python）...
        powershell -NoProfile -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
        set "PATH=%USERPROFILE%\.local\bin;%PATH%"
    )
)
where uv >nul 2>nul
if errorlevel 1 (
    echo 没装好 uv。请看 README 里「第一次运行」手动安装后再双击本文件。
    pause
    exit /b 1
)

echo 正在检查依赖（第一次要下载几分钟）...
uv sync
if errorlevel 1 (
    echo 安装依赖失败，请检查网络后重试。
    pause
    exit /b 1
)

echo 启动中，浏览器会自动打开 http://localhost:8501 ；用完关掉这个窗口即可。
uv run streamlit run app.py
pause
