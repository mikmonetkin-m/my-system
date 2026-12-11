@echo off
chcp 65001 >nul
setlocal

set "REPO_DIR=%~dp0"
if "%REPO_DIR:~-1%"=="\" set "REPO_DIR=%REPO_DIR:~0,-1%"

echo ==========================================
echo  Обновление комплекта My System с GitHub
echo ==========================================
echo Папка: %REPO_DIR%
echo.

where git >nul 2>nul
if errorlevel 1 (
    echo [ОШИБКА] Git не найден в PATH.
    echo Установите Git for Windows или скачайте архив репозитория вручную.
    pause
    exit /b 1
)

if not exist "%REPO_DIR%\.git" (
    echo [ОШИБКА] В папке "%REPO_DIR%" нет Git-репозитория (.git).
    echo Склонируйте репозиторий командой:
    echo   git clone https://github.com/mikmonetkin-m/my-system.git
    pause
    exit /b 1
)

git -C "%REPO_DIR%" pull --ff-only
if errorlevel 1 (
    echo.
    echo [ОШИБКА] Не удалось обновить репозиторий с GitHub.
    pause
    exit /b 1
)

echo.
echo Обновляем глобальные правила...
call "%REPO_DIR%\УСТАНОВИТЬ_ПРАВИЛА.bat"
