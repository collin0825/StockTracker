from cryptography.fernet import Fernet
import httpx
from fastapi.testclient import TestClient
from app.main import app
from app.config import settings
from app.runtime import llm_flags


def test_discovery_supports_many_models_on_one_endpoint(db,monkeypatch):
    class Client:
        def __enter__(self):return self
        def __exit__(self,*args):pass
        def get(self,url,**kwargs):
            assert url=='http://127.0.0.1:11434/api/tags'
            return httpx.Response(200,json={'models':[{'name':'gemma4:26b'},{'name':'qwen2.5-coder:14b'}]})
    monkeypatch.setattr('app.model_catalog.client',Client)
    with TestClient(app) as c:
        response=c.post('/api/v1/llm/models',json={'kind':'ollama','base_url':'http://127.0.0.1:11434'})
        assert [x['id'] for x in response.json()['models']]==['gemma4:26b','qwen2.5-coder:14b']
        assert not c.get('/api/v1/system').json()['llm_enabled']


def test_env_ollama_host_overrides_saved_profiles_and_model_discovery(db,monkeypatch):
    from types import SimpleNamespace
    from app.llm import build_request
    monkeypatch.setattr(settings(),'ollama_base_url','http://ollama.example.test:11434/')
    class Client:
        def __enter__(self):return self
        def __exit__(self,*args):pass
        def get(self,url,**kwargs):
            assert url=='http://ollama.example.test:11434/api/tags'
            return httpx.Response(200,json={'models':[{'name':'local-model'}]})
    monkeypatch.setattr('app.model_catalog.client',Client)
    with TestClient(app) as c:
        response=c.post('/api/v1/llm/models',json={'kind':'ollama','base_url':'http://old.example.test:11434'})
        assert response.status_code==200 and response.json()['models'][0]['id']=='local-model'
        local=next(x for x in c.get('/api/v1/llm/providers').json() if x['kind']=='ollama')
        assert local['base_url']=='http://ollama.example.test:11434' and local['endpoint_from_env']
    for model in ('local-model','another-model'):
        profile=SimpleNamespace(kind='ollama',base_url='http://old.example.test:11434',model=model,max_output_tokens=-1)
        url,_,body=build_request(profile,'system','evidence')
        assert url=='http://ollama.example.test:11434/api/chat' and body['model']==model
    cloud=SimpleNamespace(kind='gemini',base_url='https://generativelanguage.googleapis.com',model='fixture',max_output_tokens=512)
    assert build_request(cloud,'system','evidence','fake-key')[0].startswith('https://generativelanguage.googleapis.com/')


def test_env_endpoint_keeps_endpoint_validation(monkeypatch):
    import pytest
    from app.llm import effective_endpoint
    monkeypatch.setattr(settings(),'ollama_base_url','http://user:password@ollama.example.test:11434')
    with pytest.raises(ValueError,match='模型端點必須'):
        effective_endpoint('ollama','http://127.0.0.1:11434')


def test_cloud_key_saved_from_frontend_and_runtime_controls(db,monkeypatch):
    monkeypatch.setattr(settings(),'credential_encryption_key',Fernet.generate_key().decode())
    key='fake-gemini-key'
    with TestClient(app) as c:
        assert c.put('/api/v1/credentials/GEMINI_API_KEY',json={'value':key}).status_code==200
        profiles=c.get('/api/v1/llm/providers')
        assert key not in profiles.text
        assert next(x for x in profiles.json() if x['kind']=='gemini')['key_configured']
        assert c.put('/api/v1/settings/llm',json={'enabled':True,'allow_paid_llm':False}).json()=={'enabled':True,'allow_paid_llm':False}
        assert llm_flags()['enabled'] and not llm_flags()['allow_paid_llm']
        assert c.put('/api/v1/settings/llm',json={'enabled':False}).status_code==200


def test_telegram_paste_whitespace_is_trimmed_and_token_can_check_without_chat(db,monkeypatch):
    monkeypatch.setattr(settings(),'credential_encryption_key',Fernet.generate_key().decode())
    token='123456789:'+('x'*30)
    with TestClient(app) as c:
        r=c.put('/api/v1/me/telegram',json={'bot_token':'  '+token+'\n','chat_id':'  ','enabled':False})
        assert r.status_code==200 and r.json()['token_configured']
        monkeypatch.setattr('app.telegram.call',lambda *a,**kw:{'id':1,'username':'fixture_bot'})
        r=c.post('/api/v1/me/telegram/check')
        assert r.json()['status']=='token_ok'


def test_the_month_adds_up_what_was_paid_or_is_still_reserved(db):
    from datetime import datetime,timedelta
    from decimal import Decimal
    from zoneinfo import ZoneInfo
    from app.models import Provider,Usage
    began=datetime.now(ZoneInfo('Asia/Taipei')).replace(day=1,hour=0,minute=0,second=0,microsecond=0);one=db.query(Provider).first()
    for at,reserved,paid in ((began,'0.5','0.2'),(began+timedelta(minutes=1),'0.3',None),(began-timedelta(minutes=1),'9','9')):db.add(Usage(provider_id=one.id,agent_id='A1',model='x',status='ok',created_at=at,reserved_cost=Decimal(reserved),actual_cost=paid and Decimal(paid),detail={}))
    db.commit()
    with TestClient(app) as c:month=c.get('/api/v1/usage').json()['month']
    assert month['calls']==2 and Decimal(str(month['usd']))==Decimal('0.5')   # in Taipei the month began at midnight there
