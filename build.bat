@echo off
setlocal enabledelayedexpansion

rem ============================================================
rem  WuWa Hekili 打包脚本 (Windows 64-bit)
rem
rem  用法:
rem      build.bat              正常打包 (生成文件夹 + zip)
rem      build.bat --no-zip     只出文件夹, 不打 zip
rem      build.bat --keep-temp  保留 build/ 与 .spec 方便排查
rem
rem  前置条件:
rem      - 在 conda 环境 wuwahekili 里运行 (或 set PYTHON_EXE=<路径>)
rem      - 已安装 requirements.txt 与 pyinstaller
rem
rem  产物布局:
rem      WuWa_Hekili_v<VERSION>\
rem      |- WuWa_Hekili.exe
rem      |- README.md
rem      |- docs\                              使用说明配图与核心文档
rem      |- data\
rem      |  |- combat.db                       游戏配表与实测库
rem      |  |- combat\                         wiki_skills / frames_community / scaling / resources / tune_break
rem      |  |- configs\routines\               内置示范轴与用户剧本
rem      |  \- icons\{skills,avatars,general,echoes}\  技能/头像/通用/声骸图标
rem      \- _internal\
rem         |- app\assets\input\               键鼠/手柄按键提示图
rem         |- modules\axis\web\               合轴沙盘与校正台前端
rem         |- modules\storage\*.sql           建库与视图 SQL
rem         \- pipelines\assets\factory_config.json
rem
rem  编码说明:
rem      本文件必须保存为 GBK (CP936) 且不加 chcp 65001.
rem ============================================================

set VERSION=3.0.1

set APPNAME=WuWa_Hekili
set OUTDIR=%APPNAME%_v%VERSION%
set ZIPNAME=%APPNAME%_v%VERSION%_win64

set PYEXE=python
if defined PYTHON_EXE set PYEXE=%PYTHON_EXE%

set DO_ZIP=1
set KEEP_TEMP=0
for %%A in (%*) do (
    if /I "%%A"=="--no-zip" set DO_ZIP=0
    if /I "%%A"=="--keep-temp" set KEEP_TEMP=1
)

cd /d "%~dp0"

echo ==================================================
echo   %APPNAME% v%VERSION% 打包
echo ==================================================
echo.

rem ---------------------------------------------------- 0. 环境检查
echo [0/6] 检查打包环境...
%PYEXE% -c "import sys" >nul 2>nul
if errorlevel 1 (
    echo   [错误] 无法运行 %PYEXE%, 请先激活 conda 环境 wuwahekili
    echo          或 set PYTHON_EXE=^<python.exe 的完整路径^>
    goto :fail
)
%PYEXE% -c "import PyInstaller" >nul 2>nul
if errorlevel 1 (
    echo   [错误] 当前环境没有 PyInstaller, 先执行:
    echo          pip install pyinstaller
    goto :fail
)
%PYEXE% -c "import PySide6, cv2, PIL, keyboard, pygame" >nul 2>nul
if errorlevel 1 (
    echo   [错误] 缺少运行依赖, 先执行:
    echo          pip install -r requirements.txt
    goto :fail
)

echo   回归测试...
%PYEXE% -m unittest discover -s tests -p "test_*.py" >nul 2>&1 || goto :test_fail
echo   全部测试通过 (python -m unittest discover -s tests)
echo.

rem ---------------------------------------------------- 1. 清理
echo [1/6] 清理上一轮残留...
if exist "build" rmdir /s /q "build"
if exist "dist" rmdir /s /q "dist"
if exist "%OUTDIR%" rmdir /s /q "%OUTDIR%"
if exist "%ZIPNAME%.zip" del /q "%ZIPNAME%.zip"

rem ---------------------------------------------------- 2. 版本信息
echo [2/6] 生成 exe 版本信息...
%PYEXE% tools\build\make_version.py %VERSION% "build\version_info.txt"
if errorlevel 1 goto :fail

rem ---------------------------------------------------- 3. 打包
echo [3/6] 正在打包 (首次约 1-3 分钟)...
%PYEXE% -m PyInstaller -D -w --uac-admin --clean --noconfirm ^
    -n "%APPNAME%" ^
    --version-file "build\version_info.txt" ^
    --add-data "app\assets\input;app\assets\input" ^
    --add-data "pipelines\assets\factory_config.json;pipelines\assets" ^
    --add-data "modules\axis\web;modules\axis\web" ^
    --add-data "modules\storage\schema.sql;modules\storage" ^
    --add-data "modules\storage\views.sql;modules\storage" ^
    --add-data "modules\storage\user_schema.sql;modules\storage" ^
    --add-data "modules\storage\seed_echo_stats.sql;modules\storage" ^
    --hidden-import modules.storage ^
    --hidden-import modules.storage.raw_hits ^
    --hidden-import modules.axis.catalog ^
    --hidden-import modules.axis.buffs ^
    --hidden-import modules.axis.forte ^
    --hidden-import modules.axis.triggers ^
    --hidden-import modules.axis.serve ^
    --hidden-import modules.report.entry ^
    --hidden-import modules.report.atlas ^
    --hidden-import modules.report.report ^
    --hidden-import modules.report.outro_page ^
    --hidden-import pipelines.assets.window ^
    --hidden-import pipelines.kurobbs.client ^
    --hidden-import pipelines.kurobbs.login ^
    --hidden-import pipelines.kurobbs.sync ^
    --hidden-import pipelines.updater.__main__ ^
    --hidden-import pipelines.updater.runner ^
    --hidden-import app.version ^
    --hidden-import app.update_checker ^
    --exclude-module tkinter ^
    --exclude-module matplotlib ^
    --exclude-module PySide6.QtWebEngineCore ^
    --exclude-module PySide6.QtWebEngineWidgets ^
    --exclude-module PySide6.Qt3DCore ^
    --exclude-module PySide6.QtMultimedia ^
    main.py
if errorlevel 1 (
    echo   [错误] PyInstaller 打包失败, 看上面最后几行日志
    goto :fail
)

rem ---------------------------------------------------- 4. 组装
echo [4/6] 组装发布目录 [%OUTDIR%]...
mkdir "%OUTDIR%"
xcopy "dist\%APPNAME%" "%OUTDIR%\" /E /I /Y >nul
if errorlevel 1 goto :fail

rem 4.1 剧本目录
xcopy "data\configs" "%OUTDIR%\data\configs\" /E /I /Y >nul
if not exist "%OUTDIR%\data\configs\routines" mkdir "%OUTDIR%\data\configs\routines"

rem 4.2 配表库与核心 JSON (不带 _raw/ 与 user.db 隐私库)
mkdir "%OUTDIR%\data\combat" 2>nul
copy "data\combat.db" "%OUTDIR%\data\" /Y >nul
if exist "data\combat\wiki_skills.json" copy "data\combat\wiki_skills.json" "%OUTDIR%\data\combat\" /Y >nul
if exist "data\combat\frames_community.json" copy "data\combat\frames_community.json" "%OUTDIR%\data\combat\" /Y >nul
if exist "data\combat\scaling.json" copy "data\combat\scaling.json" "%OUTDIR%\data\combat\" /Y >nul
if exist "data\combat\resources.json" copy "data\combat\resources.json" "%OUTDIR%\data\combat\" /Y >nul
if exist "data\combat\tune_break.json" copy "data\combat\tune_break.json" "%OUTDIR%\data\combat\" /Y >nul

rem 4.3 图标库 (只拷贝运行期真正用到的 4 个子目录, 排除外部原始包 kenney 等)
mkdir "%OUTDIR%\data\icons" 2>nul
xcopy "data\icons\skills" "%OUTDIR%\data\icons\skills\" /E /I /Y >nul
xcopy "data\icons\avatars" "%OUTDIR%\data\icons\avatars\" /E /I /Y >nul
xcopy "data\icons\general" "%OUTDIR%\data\icons\general\" /E /I /Y >nul
if exist "data\icons\echoes" xcopy "data\icons\echoes" "%OUTDIR%\data\icons\echoes\" /E /I /Y >nul

if exist "README.md" copy "README.md" "%OUTDIR%\" /Y >nul

rem 4.4 文档与配图（README 里的相对链接依赖它们）
mkdir "%OUTDIR%\docs" 2>nul
xcopy "docs\images" "%OUTDIR%\docs\images\" /E /I /Y >nul
xcopy "docs\diagrams" "%OUTDIR%\docs\diagrams\" /E /I /Y >nul
if exist "docs\*.md" xcopy "docs\*.md" "%OUTDIR%\docs\" /Y >nul

rem ---------------------------------------------------- 5. 自检
echo [5/6] 校验发布包完整性...
set MISSING=0
call :need_file "%OUTDIR%\%APPNAME%.exe"
call :need_file "%OUTDIR%\data\combat.db"
call :need_file "%OUTDIR%\data\combat\wiki_skills.json"
call :need_file "%OUTDIR%\data\combat\frames_community.json"
call :need_file "%OUTDIR%\data\combat\scaling.json"
call :need_file "%OUTDIR%\data\combat\resources.json"
call :need_file "%OUTDIR%\data\combat\tune_break.json"
call :need_dir "%OUTDIR%\data\icons\skills"
call :need_dir "%OUTDIR%\data\icons\avatars"
call :need_dir "%OUTDIR%\data\icons\general"
call :need_dir "%OUTDIR%\_internal\app\assets\input\keyboard"
call :need_file "%OUTDIR%\_internal\pipelines\assets\factory_config.json"
call :need_dir "%OUTDIR%\_internal\modules\axis\web"
call :need_file "%OUTDIR%\_internal\modules\storage\schema.sql"
call :need_dir "%OUTDIR%\data\configs\routines"
call :need_file "%OUTDIR%\docs\images\main-window.png"
call :need_file "%OUTDIR%\docs\build.md"
call :need_file "%OUTDIR%\docs\CHANGELOG.md"
if "!MISSING!"=="1" (
    echo   [错误] 发布包缺少上面列出的文件
    goto :fail
)

rem ---------------------------------------------------- 6. 压缩
if "!DO_ZIP!"=="1" (
    echo [6/6] 压缩成 %ZIPNAME%.zip...
    if exist "%ZIPNAME%.zip" del /q "%ZIPNAME%.zip"
    %PYEXE% tools\build\make_zip.py "%OUTDIR%" "%ZIPNAME%.zip"
    if errorlevel 1 goto :fail
) else (
    echo [6/6] 跳过压缩
)

rem ---------------------------------------------------- 清理过程文件
if "%KEEP_TEMP%"=="0" (
    if exist "build" rmdir /s /q "build"
    if exist "dist" rmdir /s /q "dist"
    if exist "%APPNAME%.spec" del /q "%APPNAME%.spec"
)

echo.
echo ==================================================
echo   打包成功  v%VERSION%
echo ==================================================
echo   文件夹: %OUTDIR%\
if "!DO_ZIP!"=="1" echo   压缩包: %ZIPNAME%.zip
%PYEXE% tools\build\size_report.py "%OUTDIR%"
echo.
echo   发给别人: 解压后运行 %APPNAME%.exe (会请求管理员权限)
echo   首次运行会在 exe 同级 data\ 下生成 config.json
echo ==================================================
if /I not "%NO_PAUSE%"=="1" pause
exit /b 0

rem ==================================================== 子过程

:need_file
if not exist "%~1" (
    echo   [缺失] %~1
    set MISSING=1
)
exit /b 0

:need_dir
if not exist "%~1\" (
    echo   [缺失] %~1\
    set MISSING=1
)
exit /b 0

:test_fail
echo.
echo   [错误] 回归测试没通过, 先修好再打包:
echo          %PYEXE% -m unittest discover -s tests -p "test_*.py"
goto :fail

:fail
echo.
echo   打包已中止.
if exist "build" rmdir /s /q "build" 2>nul
if exist "dist" rmdir /s /q "dist" 2>nul
if /I not "%NO_PAUSE%"=="1" pause
exit /b 1