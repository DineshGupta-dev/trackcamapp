param([switch]$Lan, [string]$Cert = "certs/lan.pem", [string]$Key = "certs/lan-key.pem", [int]$Port = 8000)
$ErrorActionPreference = "Stop"
if (-not (Test-Path "frontend/dist/index.html")) { throw "Build the frontend first: run scripts/setup.ps1" }
if ($Lan) {
  if (-not (Test-Path $Cert) -or -not (Test-Path $Key)) { throw "LAN mode requires a locally trusted certificate and key. See README." }
  & .\.venv\Scripts\python.exe -m uvicorn backend.app.main:app --host 0.0.0.0 --port $Port --ssl-certfile $Cert --ssl-keyfile $Key
} else { & .\.venv\Scripts\python.exe -m uvicorn backend.app.main:app --host 127.0.0.1 --port $Port }
