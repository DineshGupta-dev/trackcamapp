"""M1 session coordinator. Recording and synchronization are not implemented."""
import io
import os
import secrets
import sqlite3
import time
from contextlib import closing
from pathlib import Path
from urllib.parse import urlencode

import qrcode
from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

ROOT = Path(__file__).resolve().parents[2]
DB = Path(os.environ.get("DATABASE", ROOT / "recordings" / "sessions.db"))
DB.parent.mkdir(parents=True, exist_ok=True)
app = FastAPI(title="TrackVision Sync")

def connect():
    db = sqlite3.connect(DB, timeout=10)
    db.row_factory = sqlite3.Row
    return db

with closing(connect()) as db:
    db.executescript("""CREATE TABLE IF NOT EXISTS sessions (id TEXT PRIMARY KEY, name TEXT NOT NULL, count INTEGER NOT NULL, resolution TEXT NOT NULL, fps INTEGER NOT NULL, duration INTEGER NOT NULL, controller TEXT NOT NULL, join_token TEXT NOT NULL, expires REAL NOT NULL, created REAL NOT NULL); CREATE TABLE IF NOT EXISTS cameras (session_id TEXT NOT NULL, slot TEXT NOT NULL, token TEXT NOT NULL, label TEXT NOT NULL, status TEXT NOT NULL, settings TEXT NOT NULL DEFAULT '', last_seen REAL NOT NULL, PRIMARY KEY(session_id, slot));""")
    db.commit()

class CreateSession(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    camera_count: int = Field(ge=1, le=10)
    resolution: str = Field(pattern=r"^(720p|1080p)$")
    fps: int = Field(ge=1, le=60)
    duration: int = Field(ge=1, le=14400)

class Join(BaseModel):
    token: str
    slot: str

class CameraUpdate(BaseModel):
    status: str = Field(pattern=r"^(joined|previewing|permission_denied|error)$")
    settings: str = Field(default="", max_length=1000)

class Rename(BaseModel):
    label: str = Field(min_length=1, max_length=80)

def session(db, sid):
    row = db.execute("SELECT * FROM sessions WHERE id=?", (sid,)).fetchone()
    if not row: raise HTTPException(404, "Session not found")
    return row

def auth(value, expected):
    if not value or not secrets.compare_digest(value, expected): raise HTTPException(403, "Invalid token")

def view(db, s):
    cameras = [dict(row) for row in db.execute("SELECT slot,label,status,settings,last_seen FROM cameras WHERE session_id=? ORDER BY slot", (s['id'],))]
    return {"id":s['id'],"name":s['name'],"camera_count":s['count'],"resolution":s['resolution'],"fps":s['fps'],"duration":s['duration'],"created":s['created'],"join_expires":s['expires'],"cameras":cameras,"state":"WAITING"}

@app.post('/api/sessions')
def create(data: CreateSession):
    sid, controller, token = secrets.token_urlsafe(12), secrets.token_urlsafe(32), secrets.token_urlsafe(32)
    now = time.time()
    with closing(connect()) as db:
        db.execute('INSERT INTO sessions VALUES (?,?,?,?,?,?,?,?,?,?)',(sid,data.name.strip(),data.camera_count,data.resolution,data.fps,data.duration,controller,token,now+3600,now))
        db.commit()
    return {"id":sid,"controller_token":controller,"join_token":token,"join_expires":now+3600}

@app.get('/api/sessions/{sid}')
def get_session(sid: str, x_controller_token: str = Header(default='')):
    with closing(connect()) as db:
        s = session(db,sid); auth(x_controller_token,s['controller']); return view(db,s)

@app.get('/api/sessions/{sid}/join-info')
def join_info(sid: str, token: str):
    with closing(connect()) as db:
        s = session(db,sid); auth(token,s['join_token'])
        if time.time() > s['expires']: raise HTTPException(403, 'Join link expired')
        occupied = {r['slot'] for r in db.execute('SELECT slot FROM cameras WHERE session_id=?',(sid,))}
        return {"name":s['name'],"resolution":s['resolution'],"fps":s['fps'],"slots":[f'CAM_{i:02}' for i in range(1,s['count']+1) if f'CAM_{i:02}' not in occupied]}

@app.post('/api/sessions/{sid}/join')
def join(sid: str, data: Join):
    with closing(connect()) as db:
        s=session(db,sid); auth(data.token,s['join_token'])
        if time.time()>s['expires']: raise HTTPException(403,'Join link expired')
        if data.slot not in [f'CAM_{i:02}' for i in range(1,s['count']+1)]: raise HTTPException(400,'Invalid slot')
        token=secrets.token_urlsafe(32)
        try:
            db.execute('INSERT INTO cameras VALUES (?,?,?,?,?,?,?)',(sid,data.slot,token,data.slot,'joined','',time.time())); db.commit()
        except sqlite3.IntegrityError: raise HTTPException(409,'Slot already occupied')
        return {"camera_token":token,"slot":data.slot}

@app.post('/api/sessions/{sid}/cameras/{slot}/status')
def update(sid: str, slot: str, data: CameraUpdate, x_camera_token: str = Header(default='')):
    with closing(connect()) as db:
        row=db.execute('SELECT token FROM cameras WHERE session_id=? AND slot=?',(sid,slot)).fetchone()
        if not row: raise HTTPException(404,'Camera not found')
        auth(x_camera_token,row['token']); db.execute('UPDATE cameras SET status=?,settings=?,last_seen=? WHERE session_id=? AND slot=?',(data.status,data.settings,time.time(),sid,slot)); db.commit()
        return {"ok":True}

@app.patch('/api/sessions/{sid}/cameras/{slot}')
def rename(sid: str, slot: str, data: Rename, x_controller_token: str = Header(default='')):
    with closing(connect()) as db:
        s=session(db,sid); auth(x_controller_token,s['controller'])
        result=db.execute('UPDATE cameras SET label=? WHERE session_id=? AND slot=?',(data.label.strip(),sid,slot)); db.commit()
        if not result.rowcount: raise HTTPException(404,'Camera not found')
        return {"ok":True}

@app.get('/api/sessions/{sid}/qr')
def qr(sid: str, base: str, x_controller_token: str = Header(default='')):
    from urllib.parse import urlparse
    parsed=urlparse(base)
    if parsed.scheme not in ('https','http') or not parsed.netloc or parsed.path not in ('','/') or parsed.query or parsed.fragment: raise HTTPException(400,'Invalid base URL')
    with closing(connect()) as db:
        s=session(db,sid); auth(x_controller_token,s['controller'])
        url=base.rstrip('/')+'/camera.html?'+urlencode({'session':sid,'token':s['join_token']})
        img=qrcode.make(url); out=io.BytesIO(); img.save(out,format='PNG')
        return Response(out.getvalue(),media_type='image/png',headers={'Cache-Control':'no-store'})

dist=ROOT/'frontend'/'dist'
if dist.exists(): app.mount('/',StaticFiles(directory=dist,html=True),name='frontend')
