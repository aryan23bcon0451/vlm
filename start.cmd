@echo off
cd /d "%~dp0"
curl -sf -m 5 -o nul http://127.0.0.1:8765/api/settings && (
  echo SeedGround is already running at http://localhost:8765
  if not defined SEEDGROUND_NO_BROWSER start "" http://localhost:8765
  exit /b 0
)
if not exist backend\.venv\Scripts\python.exe (
  python -m venv backend\.venv || exit /b 1
  backend\.venv\Scripts\python -m pip install -r backend\requirements.txt || exit /b 1
)
backend\.venv\Scripts\python -c "import psycopg_pool" 2>nul || backend\.venv\Scripts\python -m pip install -r backend\requirements.txt
if not exist frontend\dist\index.html (
  pushd frontend
  call npm install || exit /b 1
  call npm run build || exit /b 1
  popd
)
echo Starting SeedGround at http://localhost:8765  (Ctrl+C to stop)
if not defined SEEDGROUND_NO_BROWSER start "" /b powershell -NoProfile -WindowStyle Hidden -Command "for($i=0;$i -lt 60;$i++){try{Invoke-WebRequest -UseBasicParsing -TimeoutSec 5 http://127.0.0.1:8765/api/settings|Out-Null;Start-Process http://localhost:8765;break}catch{Start-Sleep 1}}"
backend\.venv\Scripts\python -m uvicorn seedground.main:app --app-dir backend --host 127.0.0.1 --port 8765
