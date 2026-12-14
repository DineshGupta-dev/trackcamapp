import os
import tempfile
from pathlib import Path

_tmp = tempfile.TemporaryDirectory()
os.environ['DATABASE'] = str(Path(_tmp.name) / 'test.db')
from fastapi.testclient import TestClient
from backend.app.main import app

client = TestClient(app)

def create(count=2):
    response=client.post('/api/sessions',json={'name':'Test','camera_count':count,'resolution':'720p','fps':30,'duration':60})
    assert response.status_code == 200
    return response.json()

def test_session_and_authorization():
    s=create(5)
    assert client.get(f"/api/sessions/{s['id']}").status_code == 403
    response=client.get(f"/api/sessions/{s['id']}",headers={'X-Controller-Token':s['controller_token']})
    assert response.json()['camera_count']==5
    assert client.post('/api/sessions',json={'name':'x','camera_count':11,'resolution':'720p','fps':30,'duration':60}).status_code == 422

def test_join_unique_slots_and_status():
    s=create(2); sid=s['id']; token=s['join_token']
    info=client.get(f'/api/sessions/{sid}/join-info',params={'token':token}).json()
    assert info['slots']==['CAM_01','CAM_02']
    body={'token':token,'slot':'CAM_01'}
    first=client.post(f'/api/sessions/{sid}/join',json=body)
    assert first.status_code==200
    assert client.post(f'/api/sessions/{sid}/join',json=body).status_code==409
    assert client.post(f'/api/sessions/{sid}/join',json={'token':token,'slot':'CAM_03'}).status_code==400
    assert client.post(f'/api/sessions/{sid}/cameras/CAM_01/status',json={'status':'previewing'}).status_code==403
    assert client.post(f'/api/sessions/{sid}/cameras/CAM_01/status',headers={'X-Camera-Token':first.json()['camera_token']},json={'status':'previewing','settings':'1280x720'}).status_code==200
    assert client.get(f'/api/sessions/{sid}',headers={'X-Controller-Token':s['controller_token']}).json()['cameras'][0]['status']=='previewing'

def test_qr_requires_controller_token():
    s=create(1); url=f"/api/sessions/{s['id']}/qr"
    assert client.get(url,params={'base':'https://192.168.1.5:8000'}).status_code==403
    r=client.get(url,params={'base':'https://192.168.1.5:8000'},headers={'X-Controller-Token':s['controller_token']})
    assert r.status_code==200 and r.content.startswith(b'\x89PNG')
