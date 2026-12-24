@echo off
rem Installs what is missing, builds the web app and starts CallPilot on http://localhost:8000
setlocal
cd /d "%~dp0"
if not exist .env (
  echo Copy .env.example to .env and add your SARVAM_API_KEY and APP_PASSWORD first.
  exit /b 1
)
if not exist frontend\node_modules call npm --prefix frontend ci || exit /b 1
call npm --prefix frontend run build || exit /b 1
cd backend
uv run --no-dev uvicorn --factory callpilot.main:create_app --port 8000 --log-level warning
