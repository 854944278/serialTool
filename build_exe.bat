@echo off
chcp 65001 >nul
REM ==========================================================================
REM  build_exe.bat - 打包 serial_tool（Python 串口调试助手）
REM
REM  Conda root : D:\anaconda3
REM  Conda env  : qtUI
REM  Entry      : serial_tool\serial_tool.py
REM  Icon       : ico\SerialTool.ico
REM  Output     : dist\串口工具\串口工具.exe   （onedir 目录，非单文件）
REM
REM  注意：
REM   - 本脚本不安装任何依赖；缺少 PyInstaller 时只打印手动安装命令。
REM   - 每次构建都会清空 build\ 与 dist\，但会先把 dist\串口工具\serial_rules.json
REM     （不存在则退回 serial_tool\serial_rules.json）备份到 config_backup\，
REM     构建完成后自动复制回 dist\串口工具\serial_rules.json。
REM   - 分发时请压缩整个 dist\串口工具\ 目录，不要只拷 exe。
REM ==========================================================================

setlocal

set "CONDA_ROOT=D:\anaconda3"
set "ENV_NAME=qtUI"
set "PROJ_DIR=%~dp0"
set "SRC=%PROJ_DIR%serial_tool\serial_tool.py"
set "APP_NAME=串口工具"
set "ICON=%PROJ_DIR%ico\SerialTool.ico"
set "PYI=%CONDA_ROOT%\envs\%ENV_NAME%\Scripts\pyinstaller.exe"
set "DIST_DIR=%PROJ_DIR%dist\%APP_NAME%"
set "LIVE_CFG=%DIST_DIR%\serial_rules.json"
set "DEV_CFG=%PROJ_DIR%serial_tool\serial_rules.json"
set "BACKUP_DIR=%PROJ_DIR%config_backup"

echo ==========================================================
echo  Build %APP_NAME%.exe    env: %ENV_NAME%
echo ==========================================================
echo.

echo [1/6] Checking environment ...
if not exist "%CONDA_ROOT%\Scripts\activate.bat" (
    echo   [ERROR] conda activate script not found: %CONDA_ROOT%\Scripts\activate.bat
    goto :fail
)
if not exist "%SRC%" (
    echo   [ERROR] source file not found: %SRC%
    goto :fail
)
if not exist "%ICON%" (
    echo   [ERROR] icon file not found: %ICON%
    echo           把图标放好后再运行本脚本（支持 .ico）。
    goto :fail
)
if not exist "%PYI%" (
    echo   [ERROR] PyInstaller not found in env %ENV_NAME%.
    echo           Install it manually, then re-run this script:
    echo             "%CONDA_ROOT%\Scripts\activate.bat" %ENV_NAME%
    echo             conda install -c conda-forge pyinstaller
    goto :fail
)
echo   OK: conda root, source file, icon and PyInstaller all found.
echo.

echo [2/6] Activating conda env "%ENV_NAME%" ...
call "%CONDA_ROOT%\Scripts\activate.bat" %ENV_NAME%
if errorlevel 1 (
    echo   [ERROR] failed to activate conda env "%ENV_NAME%".
    goto :fail
)
for /f "delims=" %%v in ('python --version 2^>^&1') do echo   %%v
echo   python: %CONDA_PREFIX%
echo.

echo [3/6] Backing up serial_rules.json ...
set "TS=latest"
for /f "delims=" %%t in ('powershell -NoProfile -Command "Get-Date -Format yyyyMMdd_HHmmss" 2^>nul') do set "TS=%%t"
set "SAVED_CFG="
if exist "%LIVE_CFG%" set "SAVED_CFG=%LIVE_CFG%"
if not defined SAVED_CFG if exist "%DEV_CFG%" set "SAVED_CFG=%DEV_CFG%"
if not exist "%BACKUP_DIR%" mkdir "%BACKUP_DIR%"
if defined SAVED_CFG (
    copy /y "%SAVED_CFG%" "%BACKUP_DIR%\serial_rules_%TS%.json" >nul
    echo   Source : %SAVED_CFG%
    echo   Backup : %BACKUP_DIR%\serial_rules_%TS%.json
) else (
    echo   [WARN] serial_rules.json not found, skip backup.
)
echo.

echo [4/6] Cleaning previous build output ...
if exist "%PROJ_DIR%build" rmdir /s /q "%PROJ_DIR%build"
if exist "%PROJ_DIR%dist"  rmdir /s /q "%PROJ_DIR%dist"
echo   Done.
echo.

echo [5/6] Running PyInstaller (this may take 1-3 minutes) ...
cd /d "%PROJ_DIR%"
"%PYI%" ^
  --noconfirm ^
  --clean ^
  --onedir ^
  --windowed ^
  --name "%APP_NAME%" ^
  --icon "%ICON%" ^
  --add-data "%ICON%;." ^
  --distpath "%PROJ_DIR%dist" ^
  --workpath "%PROJ_DIR%build" ^
  --specpath "%PROJ_DIR%build" ^
  --exclude-module tkinter ^
  --exclude-module matplotlib ^
  --exclude-module numpy ^
  --exclude-module pandas ^
  --exclude-module scipy ^
  --exclude-module PyQt5 ^
  --exclude-module PySide6 ^
  --exclude-module IPython ^
  "%SRC%"

if errorlevel 1 (
    echo.
    echo   [ERROR] PyInstaller build failed. See the log above.
    goto :fail
)
echo.

echo [6/6] Restoring serial_rules.json into the new dist folder ...
if not defined SAVED_CFG goto :cfg_skip
if not exist "%DIST_DIR%" goto :cfg_skip
copy /y "%BACKUP_DIR%\serial_rules_%TS%.json" "%DIST_DIR%\serial_rules.json" >nul
if errorlevel 1 (
    echo   [WARN] restore failed, copy it manually from %BACKUP_DIR%
) else (
    echo   Restored: %DIST_DIR%\serial_rules.json
)
goto :cfg_done

:cfg_skip
echo   [WARN] nothing to restore - new dist folder has no serial_rules.json.
echo          The GUI will create a default config on first run.

:cfg_done
echo.
echo   Output: %PROJ_DIR%dist\%APP_NAME%\%APP_NAME%.exe
if exist "%PROJ_DIR%dist\%APP_NAME%\%APP_NAME%.exe" (
    for %%f in ("%PROJ_DIR%dist\%APP_NAME%\%APP_NAME%.exe") do echo   Size  : %%~zf bytes
) else (
    echo   [WARN] expected exe not found, check the log above.
    goto :fail
)
echo.
echo   Run it with:  dist\%APP_NAME%\%APP_NAME%.exe
echo   Config: serial_rules.json sits next to the exe and is backed up to
echo           config_backup\ before every build, then copied back into dist.
echo   Copy the whole dist\%APP_NAME%\ folder when deploying.
echo.
echo BUILD_SUCCESS
goto :end

:fail
echo.
echo BUILD_FAILED
endlocal
pause
exit /b 1

:end
endlocal
pause
exit /b 0
