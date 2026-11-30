@echo off
setlocal
cd /d "%~dp0"
echo Attendance Dashboard - office network launcher
echo.
echo If this is the first launch, create the administrator sign-in when prompted.
"%~dp0venv\Scripts\python.exe" "%~dp0create_admin_user.py"
if errorlevel 1 (
  echo.
  echo Could not prepare the admin sign-in. Check PostgreSQL and try again.
  pause
  exit /b 1
)
echo.
echo Portal URL: http://192.168.0.179:5000/
echo Admin URL:  http://192.168.0.179:5000/admin
echo User URL:   http://192.168.0.179:5000/portal
echo Create user accounts from the Admin portal.
echo Keep this window open while HR is using the dashboard.
echo.
set APP_HOST=0.0.0.0
set APP_PORT=5000
"%~dp0venv\Scripts\python.exe" app.py
pause
