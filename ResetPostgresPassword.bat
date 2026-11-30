@echo off
setlocal

fltmc >nul 2>&1
if errorlevel 1 (
    echo Requesting Administrator access...
    powershell -NoProfile -ExecutionPolicy Bypass -Command "Start-Process -FilePath '%~f0' -Verb RunAs"
    exit /b
)

set "HELPER=%~dp0ResetPostgresPassword.ps1"
if not exist "%HELPER%" (
    echo ERROR: Could not find "%HELPER%".
    pause
    exit /b 1
)

powershell -NoProfile -ExecutionPolicy Bypass -File "%HELPER%"
if errorlevel 1 (
    echo.
    echo Password reset failed. Review the error above.
    pause
    exit /b 1
)

echo.
echo PostgreSQL password reset complete. DB_PASSWORD was updated in .env.
echo You can now start the app with: python app.py
pause
