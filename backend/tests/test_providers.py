from types import SimpleNamespace
from decimal import Decimal
from concurrent.futures import ThreadPoolExecutor
import httpx
import pytest
from app.llm import build_request,normalize,analyze,reserve
from app.models import Provider,Budget,Usage,Agent
from app.config import settings
from sqlalchemy import select,func


@pytest.mark.parametrize('kind,base,ending,header',[('ollama','http://127.0.0.1:11434','/api/chat',None),('openai','https://api.openai.com/v1','/v1/responses','Authorization'),('gemini','https://generativelanguage.googleapis.com',':generateContent','x-goog-api-key'),('claude','https://api.anthropic.com/v1','/v1/messages','x-api-key')])
def test_native_payloads(kind,base,ending,header):
    p=SimpleNamespace(kind=kind,base_url=base,model='test-model',key_ref='TEST_API_KEY',max_output_tokens=512)
    url,headers,body=build_request(p,'system','evidence','not-a-real-key')
    assert url.endswith(ending)
    assert '/v1/v1/' not in url
    if header:assert header in headers
    if kind=='openai':assert body['store'] is False and body['max_output_tokens']==512
    if kind=='gemini':assert body['generationConfig']['responseMimeType']=='application/json'
    if kind=='claude':assert body['max_tokens']==512
    if kind=='ollama':assert body['stream'] is False and 'format' in body


def test_response_text_not_assumed_to_be_first_output():
    value={'output':[{'type':'reasoning','content':[]},{'type':'message','content':[{'type':'output_text','text':'{"ok":true}'}]}],'usage':{'input_tokens':10,'output_tokens':5},'status':'completed'}
    assert normalize('openai',value)==('{"ok":true}',10,5,False)


def test_disabled_llm_never_sends_network(monkeypatch):
    monkeypatch.setattr(settings(),'llm_enabled',False)
    def fail(*args,**kwargs):raise AssertionError('Network must not be reached')
    monkeypatch.setattr(httpx.Client,'post',fail)
    with pytest.raises(ValueError,match='全域 LLM 開關已關閉'):analyze('A6',{'items':[]})


def test_budget_reservations_are_atomic(db,monkeypatch):
    monkeypatch.setattr(settings(),'allow_paid_llm',True)
    budget=db.get(Budget,'global');budget.daily_limit=Decimal('.000003');budget.monthly_limit=Decimal('.000003')
    db.get(Agent,'A6').config={'max_calls':100,'daily_budget':.000003}
    p=Provider(name='budget-test',kind='openai',base_url='https://api.openai.com',model='fixture',enabled=True,is_free=False,input_price=Decimal(1),output_price=Decimal(1),max_output_tokens=1,daily_calls=100)
    db.add(p);db.commit()
    def attempt(_):
        try:reserve(p,'A6',1);return True
        except ValueError:return False
    with ThreadPoolExecutor(max_workers=4) as pool:results=list(pool.map(attempt,range(4)))
    assert sum(results)==1
    assert db.scalar(select(func.count()).select_from(Usage))==1


def test_agent_call_limit_is_independent_of_provider(db):
    db.get(Agent,'A3').config={'max_calls':1,'daily_budget':0}
    p=Provider(name='free-fixture',kind='ollama',base_url='http://127.0.0.1:11434',model='fixture',enabled=True,is_free=True,max_output_tokens=10,daily_calls=10)
    db.add(p);db.commit()
    reserve(p,'A3',10)
    with pytest.raises(ValueError,match='Agent'):reserve(p,'A3',10)


def test_mocked_inference_validates_evidence_without_network(db,monkeypatch):
    monkeypatch.setattr(settings(),'llm_enabled',True)
    p=Provider(name='local-fixture',kind='ollama',base_url='http://127.0.0.1:11434',model='fixture',enabled=True,is_free=True,max_input_tokens=6000,max_output_tokens=500,daily_calls=10)
    db.add(p);db.flush()
    agent=db.get(Agent,'A6');agent.provider_id=p.id;agent.llm_enabled=True
    db.commit()
    expected={'summary':'測試摘要','observations':[{'topic':'fixture','summary':'根據測試來源','evidence_ids':['source-1'],'counterpoints':[],'invalidation':'資訊更新'}],'missing_data':[]}
    import json
    def reply(request):
        # The model reads and writes short numbers, and can choose no others; the caller gets the real ones.
        body=json.loads(request.content);assert json.loads(body['messages'][1]['content'])['items'][0]['id']=='e1' and body['format']['$defs']['Finding']['properties']['evidence_ids']['items']=={'type':'string','enum':['e1']}
        return httpx.Response(200,json={'message':{'content':json.dumps(expected).replace('source-1','e1')},'prompt_eval_count':100,'eval_count':50,'done_reason':'stop'})
    with httpx.Client(transport=httpx.MockTransport(reply)) as mock:
        result=analyze('A6',{'items':[{'id':'source-1','title':'測試資料'}]},http=mock)
    assert result==expected
    assert db.scalar(select(Usage.status))=='ok'
