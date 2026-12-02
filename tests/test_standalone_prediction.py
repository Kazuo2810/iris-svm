"""Exercise a real artifact and real isolated database, without production credentials."""
import os
import subprocess
import sys
from pathlib import Path


def test_standalone_prediction_persists_and_rejects_invalid_requests(tmp_path):
    env = {**os.environ, 'MODEL_KEY': 'SVM_RBF',
           'DATABASE_URL': 'sqlite:///' + str(tmp_path/'history.db'),
           'JWT_SECRET': 'test-signing-key-only-at-least-32-characters',
           'IDP_ISSUER': 'https://test-idp.example', 'OAUTH_CLIENT_ID': 'iris-app',
           'OAUTH_REQUIRED_SCOPE': 'iris:access'}
    code = '''
import time, jwt
from fastapi.testclient import TestClient
from sqlalchemy import select, func
import model_api
secret='test-signing-key-only-at-least-32-characters'
now=int(time.time())
claims={'iss':'https://test-idp.example','aud':'iris-app','client_id':'iris-app',
'scope':['iris:access'],'sub':'test-user','username':'test-user','name':'Test User',
'is_admin':False,'iat':now,'exp':now+120}
token=jwt.encode(claims,secret,algorithm='HS256')
headers={'X-Session-Token':token, 'X-CSRF-Token':'test-csrf'}
cookies={'iris_csrf_token':'test-csrf'}
payload={'sepal_length':5.1,'sepal_width':3.5,'petal_length':1.4,'petal_width':0.2}
with TestClient(model_api.app) as client:
 assert client.get('/health').status_code==200
 assert client.post('/predict',json=payload).status_code==401
 assert client.post('/predict',json={},headers=headers,cookies=cookies).status_code==422
 for path in ['/predict','/api/predict']:
  result=client.post(path,json=payload,headers=headers,cookies=cookies)
  assert result.status_code==200,result.text
  assert result.json()['prediction']=='setosa'
  assert result.json()['saved'] is True
 with model_api.db.engine.connect() as connection:
  assert connection.execute(select(func.count()).select_from(model_api.db.logs['SVM_RBF'])).scalar_one()==2
 claims['aud']='other-app'
 bad=jwt.encode(claims,secret,algorithm='HS256')
 assert client.post('/predict',json=payload,headers={**headers,'X-Session-Token':bad},cookies=cookies).status_code==401
'''
    result = subprocess.run([sys.executable, '-c', code], env=env,
                            cwd=Path(__file__).resolve().parents[1], capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stdout + result.stderr
