@echo off
chcp 65001 >nul
REM ============================================
REM  Auto-Trading PyInstaller 打包脚本 (uv 版)
REM
REM  打包思路：
REM    1. 使用 uv 管理依赖+环境，构建干净隔离的虚拟环境
REM    2. 后端 Flask 服务打包成 exe（控制台模式，仅显示后台日志）
REM    3. 前端 index.html 放在 exe 同级 templates/ 目录，不打包进 exe
REM       方便随时修改前端界面
REM    4. exe 启动后自动打开浏览器访问 http://localhost:5000
REM    5. dataset/strategy 等数据目录放在 exe 同级目录
REM
REM  目录结构（打包后）:
REM    dist/Auto-Trading/
REM      ├── Auto-Trading.exe        (后端服务)
REM      ├── templates/index.html    (前端页面，可随时修改)
REM      ├── dataset/                (行情数据，需手动复制)
REM      └── ...其他依赖文件
REM ============================================

cd /d "%~dp0"

REM ============================================
REM [1/6] 安装 uv（如未安装）
REM ============================================
echo [1/6] 检查 uv...
where uv >nul 2>&1
if errorlevel 1 (
    echo uv 未安装，正在安装...
    powershell -ExecutionPolicy ByPass -Command "irm https://astral.sh/uv/install.ps1 | iex"
    REM 刷新 PATH，使当前会话能找到 uv
    set "PATH=%USERPROFILE%\.local\bin;%PATH%"
    where uv >nul 2>&1
    if errorlevel 1 (
        echo [错误] uv 安装失败，请手动安装: https://docs.astral.sh/uv/
        pause
        exit /b 1
    )
)
for /f "delims=" %%v in ('uv --version') do set UV_VER=%%v
echo uv 版本: %UV_VER%

REM ============================================
REM [2/6] 使用 uv 创建干净虚拟环境
REM ============================================
echo [2/6] 创建 uv 虚拟环境...
REM 如已存在 .uv-build 则先删除，确保环境干净
if exist ".uv-build" rmdir /s /q .uv-build
uv venv .uv-build --python 3.11
if errorlevel 1 (
    echo [错误] 虚拟环境创建失败
    pause
    exit /b 1
)

REM 激活虚拟环境
call .uv-build\Scripts\activate.bat

REM ============================================
REM [3/6] 使用 uv pip 安装依赖
REM ============================================
echo [3/6] 安装依赖...
uv pip install -r requirements.txt pyinstaller
if errorlevel 1 (
    echo [错误] 依赖安装失败
    pause
    exit /b 1
)

REM ============================================
REM [4/6] 清理旧构建
REM ============================================
echo [4/6] 清理旧构建...
if exist "build" rmdir /s /q build
if exist "dist" rmdir /s /q dist
if exist "Auto-Trading.spec" del /q Auto-Trading.spec

REM ============================================
REM [5/6] PyInstaller 打包（控制台模式，onedir）
REM ============================================
echo [5/6] 开始打包（控制台模式，onedir）...
REM 注意：
REM   - 控制台模式，保留窗口显示 Flask 日志和启动信息
REM   - 不打包 templates/（index.html 放 exe 同级目录，方便修改）
REM   - 不打包 dataset/（数据文件太大，由用户自行放置）
pyinstaller --noconfirm ^
    --name "Auto-Trading" ^
    --add-data "strategy;strategy" ^
    --hidden-import "pandas._libs.tslibs.timedeltas" ^
    --hidden-import "pandas._libs.tslibs.np_datetime" ^
    --hidden-import "pyarrow" ^
    --collect-submodules "strategy" ^
    --collect-submodules "flask" ^
    --exclude-module "tqsdk" ^
    --exclude-module "vnpy" ^
    --exclude-module "matplotlib" ^
    --exclude-module "PySide6" ^
    --exclude-module "shiboken6" ^
    --exclude-module "scipy" ^
    --exclude-module "IPython" ^
    --exclude-module "jedi" ^
    --exclude-module "parso" ^
    --exclude-module "tornado" ^
    --exclude-module "zmq" ^
    --exclude-module "pyzmq" ^
    --exclude-module "notebook" ^
    --exclude-module "nbformat" ^
    --exclude-module "ipykernel" ^
    --exclude-module "ipywidgets" ^
    --exclude-module "jsonschema" ^
    --exclude-module "lxml" ^
    --exclude-module "PIL" ^
    --exclude-module "contourpy" ^
    --exclude-module "kiwisolver" ^
    --exclude-module "cryptography" ^
    --exclude-module "psutil" ^
    --exclude-module "win32com" ^
    --exclude-module "pythoncom" ^
    --exclude-module "pywin32" ^
    app.py

if errorlevel 1 (
    echo [错误] PyInstaller 打包失败
    pause
    exit /b 1
)

REM ============================================
REM [6/6] 复制前端文件 + 完成
REM ============================================
echo [6/6] 复制前端文件到输出目录...
xcopy "templates" "dist\Auto-Trading\templates\" /E /I /Y

echo.
echo ============================================
echo   打包完成！
echo ============================================
echo.
echo   可执行文件: dist\Auto-Trading\Auto-Trading.exe
echo   前端页面:   dist\Auto-Trading\templates\index.html
echo.
echo   使用方式:
echo     1. 双击 Auto-Trading.exe 启动后端服务
echo     2. 控制台窗口将显示后台运行日志
echo     3. 浏览器将自动打开 http://localhost:5000
echo     4. 如需修改前端界面，直接编辑 templates\index.html 后刷新浏览器即可
echo.
echo   注意: dataset 目录需手动复制到 dist\Auto-Trading\ 下
echo.
pause
