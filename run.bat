@echo off
REM ============================================
REM  Auto-Trading 一键启动脚本 (Windows)
REM ============================================

cd /d "%~dp0"

REM 检查虚拟环境是否存在
if not exist ".venv" (
    echo [1/3] 创建虚拟环境...
    python -m venv .venv
)

echo [2/3] 安装依赖...
call .venv\Scripts\activate.bat
pip install -r requirements.txt -q

echo [3/3] 启动应用...
python app.py

pause
