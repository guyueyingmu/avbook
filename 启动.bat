@echo off
setlocal enabledelayedexpansion
title AvBook 本地展示站 - 关闭此窗口即停止服务
set "ROOT=%~dp0"

REM ---------- 已经在运行？先停止旧服务，再重新启动 ----------
REM 用 /theme.css 的身份特征（--nav-text）判断，不碰数据库，库正在替换时也能答话
set "RESTART_PORT="
for %%P in (8765 8766 8767) do (
    if not defined RESTART_PORT (
        curl -s --max-time 1 "http://127.0.0.1:%%P/theme.css" 2>nul | findstr /C:"--nav-text" >nul
        if not errorlevel 1 set "RESTART_PORT=%%P"
    )
)
if defined RESTART_PORT (
    echo.
    echo 检测到 AvBook 正在 !RESTART_PORT! 端口运行，正在停止旧服务……
    set "OLD_PID="
    for /f "tokens=5" %%A in ('netstat -ano ^| findstr /C:":!RESTART_PORT! " ^| findstr /C:"LISTENING"') do set "OLD_PID=%%A"
    REM 把旧窗口的 token 写入 replaced.id：旧窗口的 python 退出后读到自己的 token 就自动关闭窗口
    if exist "%ROOT%.run\window.id" (
        set "OLD_TOKEN="
        set /p OLD_TOKEN=<"%ROOT%.run\window.id"
        if defined OLD_TOKEN >"%ROOT%.run\replaced.id" echo !OLD_TOKEN!
    )
    if defined OLD_PID (
        taskkill /F /PID !OLD_PID! >nul 2>nul
    )
    REM 等待端口释放（最多约 25 秒）
    for /l %%I in (1,1,25) do (
        netstat -ano | findstr /C:":!RESTART_PORT! " | findstr /C:"LISTENING" >nul
        if errorlevel 1 goto :restart_freed
        ping -n 2 127.0.0.1 >nul
    )
)
:restart_freed
if defined RESTART_PORT (
    netstat -ano | findstr /C:":!RESTART_PORT! " | findstr /C:"LISTENING" >nul
    if not errorlevel 1 (
        echo 警告：旧服务未能停止（可能权限不足），将尝试使用其他端口。
    ) else (
        echo 旧服务已停止，正在重新启动……
    )
)

REM ---------- 选一个空闲端口 ----------
set "PORT="
for %%P in (8765 8766 8767) do (
    if not defined PORT (
        netstat -ano | findstr /C:":%%P " | findstr /C:"LISTENING" >nul
        if errorlevel 1 set "PORT=%%P"
    )
)
if not defined PORT (
    echo.
    echo 端口 8765、8766、8767 都被其他程序占用了。
    echo 请先关闭占用这些端口的程序，再重新双击本文件。
    echo.
    pause
    exit /b 1
)

REM ---------- 找 Python：优先内置 runtime（便携版），其次项目虚拟环境 ----------
set "PY="
if exist "%ROOT%runtime\python\python.exe" set "PY=%ROOT%runtime\python\python.exe"
if not defined PY if exist "%ROOT%.venv\Scripts\python.exe" set "PY=%ROOT%.venv\Scripts\python.exe"
if not defined PY (
    where python >nul 2>nul
    if not errorlevel 1 set "PY=python"
)
if not defined PY (
    echo.
    echo 未找到 Python。请先安装 Python 3.11 或更高版本，
    echo 并在项目根目录执行：python -m venv .venv ^&^& .venv\Scripts\python.exe -m pip install -r requirements.txt
    echo.
    pause
    exit /b 1
)
"%PY%" -c "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)" >nul 2>nul
if errorlevel 1 (
    echo.
    echo 当前 Python 版本过低或不可用，需要 Python 3.11 或更高版本。
    echo.
    pause
    exit /b 1
)

cd /d "%ROOT%"

REM ---------- 没有主库时先创建空库 ----------
if not exist "%ROOT%data\javdb.db" (
    echo.
    echo 未找到数据库 data\javdb.db，正在创建空库……
    "%PY%" "%ROOT%tools\init_db.py" --dst "%ROOT%data\javdb.db"
    if errorlevel 1 (
        echo 创建空库失败，请检查上面的错误信息。
        pause
        exit /b 1
    )
)

REM ---------- 记录当前窗口 token：被新的 启动.bat 替换时旧窗口自动关闭 ----------
if not exist "%ROOT%.run" mkdir "%ROOT%.run" >nul 2>nul
set "WINDOW_TOKEN=%RANDOM%%RANDOM%%RANDOM%"
>"%ROOT%.run\window.id" echo %WINDOW_TOKEN%

echo.
echo ============================================================
echo   AvBook 本地展示站
echo.
echo   地址：http://127.0.0.1:%PORT%/
echo   关闭这个窗口 = 停止服务
echo ============================================================
echo.

REM 服务起来后再开浏览器（ping 延时约 3 秒，不依赖 timeout 命令）
if not defined AVBOOK_NO_BROWSER start "" /min cmd /c "ping -n 4 127.0.0.1 >nul & explorer http://127.0.0.1:%PORT%/"

"%PY%" -m avbook.server --port %PORT%

REM 被新的 启动.bat 替换时自动关闭窗口；其余情况保留 pause 方便查看报错
set "REPLACED_TOKEN="
if exist "%ROOT%.run\replaced.id" set /p REPLACED_TOKEN=<"%ROOT%.run\replaced.id"
if defined REPLACED_TOKEN if "!REPLACED_TOKEN!"=="%WINDOW_TOKEN%" (
    del "%ROOT%.run\replaced.id" >nul 2>nul
    exit /b 0
)
echo.
echo 服务已停止。按任意键关闭窗口。
pause >nul
