@echo off
chcp 65001 >nul
setlocal

set "SRC_DIR=%~dp0global-rules"
set "DST_DIR=%USERPROFILE%\.gemini\config\rules"

echo ==========================================
echo  Установка глобальных правил Antigravity
echo ==========================================
echo Источник: %SRC_DIR%
echo Папка назначения: %DST_DIR%
echo.

if not exist "%SRC_DIR%" (
    echo [ОШИБКА] Папка "%SRC_DIR%" не найдена.
    pause
    exit /b 1
)

if not exist "%DST_DIR%" (
    mkdir "%DST_DIR%"
    if errorlevel 1 (
        echo [ОШИБКА] Не удалось создать папку "%DST_DIR%".
        pause
        exit /b 1
    )
)

copy /Y "%SRC_DIR%\*.md" "%DST_DIR%\" >nul
if errorlevel 1 (
    echo [ОШИБКА] Не удалось скопировать файлы правил.
    pause
    exit /b 1
)

echo [OK] Правила успешно установлены в "%DST_DIR%".
echo Скопированные файлы:
dir /b "%SRC_DIR%\*.md"
echo.
pause
