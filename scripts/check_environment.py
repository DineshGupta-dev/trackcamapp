import importlib
import sys
import shutil
for name in ('fastapi','uvicorn','qrcode'):
    try: importlib.import_module(name); print(f'{name}: OK')
    except ImportError: print(f'{name}: missing')
for name in ('ffmpeg','ffprobe'):
    print(f'{name}: {shutil.which(name) or "not found (needed for later milestones)"}')
print(f'Python: {sys.version}')
