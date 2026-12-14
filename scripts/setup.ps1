$ErrorActionPreference = "Stop"
python -m venv .venv
& .\.venv\Scripts\python.exe -m pip install -r requirements.txt
Push-Location frontend
try { npm.cmd install; npm.cmd run build } finally { Pop-Location }
& .\.venv\Scripts\python.exe scripts/check_environment.py
