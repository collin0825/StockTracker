"""A role as one thing to read and save; what one flow has of its own; new texts that go into use with a flow; why an answer was
refused; and how far a trial is."""
import inspect
import itertools
import json
import re
from datetime import timedelta
from types import SimpleNamespace
import httpx
from sqlalchemy import select
from app import llm,llm_routing
from app.agent_schedule import dispatch_event
from app.core.catchup import Due
from app.db import now
from app.flow_steps import BY_ID
from app.models import Agent,Fact,Job,Provider,Report,StepResult,Usage,WorkflowEvent
from app.modules.compose import data,layout as L
from app.modules.compose.sheet import DATA
from app.modules.prompts import progress
from app.modules.prompts.models import PromptVersion
from app.research_runs import flows
from app.worker import run_one
from test_auth import make_user
from test_compose import FLOW,PROMPT,ROLES,STAMP,arrange,by_step,client,home,role,route,scheduled,start,team,tried,work   # noqa: F401  (fixtures)
from test_research_runs import people,view   # noqa: F401

TRIALS='/api/v1/research-trials'
NEW='你負責看籌碼，換一種說法，只說方向。'


def one(rid):r=client().get(f'{ROLES}/{rid}');assert r.status_code==200,r.text;return r.json()


def put(rid,ok=True,**kw):r=client().put(ROLES+'/'+rid,json=kw);assert not ok or r.status_code==200,r.text;return r.json() if ok else r


def draft(pid,text=NEW,scope=''):r=client().put(f'/api/v1/prompts/{pid}/draft',json={'text':text,'scope':scope});assert r.status_code==200,r.text;return r.json()


def use(pid,row):assert client().post(f"/api/v1/prompts/{pid}/versions/{row['id']}/activate",json={'confirm':True}).status_code==200


def activate(vid,flow=FLOW,**kw):return client().post(f'{flow}/versions/{vid}/activate',json=kw)


# ---------- one shape ----------

def test_every_role_has_the_same_shape(db,home,team):
    seen=client().get(ROLES).json()['roles'];assert [x['id'] for x in seen]==['A1','A2','A3','A4','A5','A6','A7','A8','A9','A10','A11',team.industry,team.chips,team.objection] and len({tuple(x) for x in seen})==1
    by={x['id']:x for x in seen};assert {k:by[k]['kind'] for k in ('A1','A3','A4','A6','A7','A10')}=={'A1':'download','A3':'analysis','A4':'program','A6':'summary','A7':'send','A10':'assistant'} and by[team.objection]['kind']=='objection'
    assert [[p['id'] for p in by[k]['prompts']] for k in ('A1','A3','A6','A9','A10','A11',team.chips)]==[[],['digest'],['report','strategy'],['classify'],['answer','filings','plan'],['bill','sentence','receipt','statement'],['role:'+team.chips]]
    assert by['A4']['can']==['enabled'] and 'prompts' not in by['A11']['can'] and 'data' in by['A6']['fixed'] and set(by[team.chips]['fixed'])=={'ai'} and all(x['reads'] and x['makes'] for x in seen)
    assert [(f['id'],f['in_use'],f['arranged'],[s['id'] for s in f['steps']]) for f in by['A3']['flows']]==[('event-holiday',True,False,['news','digest']),('event-preopen',True,True,['news','digest']),('event-postclose',True,False,['news','digest'])]
    full=one('A3');assert full['prompts'][0]['scopes'][0]['versions']==[] and tuple(full)==tuple(by['A3'])


def test_the_same_data_has_one_name_everywhere(db,home):
    from app.workflows import gather
    seen=client().get(ROLES).json();names={x['id']:x['name'] for x in seen['data']};assert names['global']=='美股與總經（含利率、匯率）'==BY_ID['us'].name and names['news']=='新聞與公告' and BY_ID['digest'].reads.startswith(names['news']) and BY_ID['report'].reads.startswith('、'.join(names[x] for x in DATA['A6']))
    kinds={k for x in set(DATA['A6'])-{'flows'} for k in data.KINDS.get(x,(x,))};assert kinds==set(re.findall(r"'type':'(\w+)'",inspect.getsource(gather)))|{'news'}   # who buys and sells is part of the industries


# ---------- saving ----------

def test_a_role_is_saved_in_one_go(db,home,team):
    before=one(team.chips);pid='role:'+team.chips
    x=put(team.chips,name='籌碼觀察',data=['flows','market'],fields=[{'name':'是否一致','kind':'flag'}],route=route(home.id,think=True),max_calls=9,prompts=[{'id':pid,'text':NEW,'note':'縮短'}])
    assert x['saved']==['name','data','fields','route','max_calls','prompts'] and (x['name'],x['data'],x['max_calls'],x['model']['think'])==('籌碼觀察',['market','flows'],9,True) and x['description']==before['description'] and x['enabled']
    scope=x['prompts'][0]['scopes'][0];assert scope['active']['version']==1 and (scope['draft']['text'],scope['draft']['note'],scope['draft']['passed'])==(NEW,'縮短',False) and len(scope['versions'])==2 and '是否一致' in x['prompts'][0]['rules']
    again=put(team.chips,**{k:x[k] for k in ('name','description','kind','data','fields','route','max_calls','daily_budget','enabled','ai')},prompts=[{'id':pid,'text':NEW,'note':'縮短'}]);assert again['saved']==[]   # a form that sends all it has
    assert put(team.chips,ok=False,description='新的說明',prompts=[{'id':'digest','text':NEW}]).status_code==404 and one(team.chips)['description']==before['description']   # all of it or nothing
    for bad in ({'route':None},{'route':route('gone')},{'name':'產業分析師'},{'data':[]},{'data':['holdings']},{'max_calls':0}):assert put(team.chips,ok=False,**bad).status_code==422,bad


def test_a_built_in_role_is_saved_the_same_way(db,people,home):
    text='你是財經新聞編輯，只選一件最重要的事。';asked=lambda n:next(j for j in scheduled(db,STAMP+timedelta(days=n)) if j.kind=='event_digest').payload['route']
    x=put('A3',max_calls=20,route=route(home.id,think=True),prompts=[{'id':'digest','scope':'event-preopen','text':text}]);assert x['saved']==['route','max_calls','prompts'] and [s['scope'] for s in x['prompts'][0]['scopes']]==['','event-preopen'] and asked(0)==route(home.id,think=True)
    for sent,said in (({'name':'新名字'},'名稱'),({'data':['market']},'資料'),({'fields':[{'name':'甲','kind':'flag'}]},'格式'),({'route':None},'模型')):
        r=put('A3',ok=False,enabled=False,**sent);assert r.status_code in (409,422) and said in r.text
    assert one('A3')['enabled'] and put('A4',ok=False,route=route(home.id)).status_code==409 and put('A4',enabled=False)['saved']==['enabled'] and put('A11',ok=False,prompts=[{'id':'bill','text':text}]).status_code==409


def test_the_model_of_the_assistants_is_where_it_always_was(db,home):
    from app.modules.ledger import settings as ledger
    cloud=Provider(name='cloud',kind='openai',base_url='https://api.openai.com',model='gpt',enabled=True,is_free=False);db.add(cloud);db.commit();plain=route(home.id);both={**plain,'llm_mode':'local_then_cloud','cloud_provider_id':cloud.id}
    assert one('A9')['route'] is None and put('A9',route=both)['route']=={**both,'think':None};db.expire_all()
    s=ledger.load(db);assert s.classify_route.llm_mode=='local_then_cloud' and s.advisor_route.llm_mode=='off' and db.get(Agent,'A9').llm_enabled and not db.get(Agent,'A10').llm_enabled
    assert put('A9',route=None)['ai'] is False and put('A9',ok=False,route={**plain,'think':True}).status_code==422
    x=put('A11',route=plain,ai=True);assert set(x['saved'])<={'route','ai'} and x['model']['models'][0]['id']==home.id and put('A11',ok=False,route=both).status_code==422;db.expire_all();assert db.get(Agent,'A11').provider_id==home.id


# ---------- what one flow has of its own ----------

def other_model(db):
    row=Provider(name='second',kind='ollama',base_url='http://127.0.0.1:11434',model='gemma4-small',enabled=True,is_free=True,max_input_tokens=60000,max_output_tokens=-1,daily_calls=50);db.add(row);db.commit();return row.id


def test_a_flow_follows_the_shared_settings_until_it_has_its_own(db,people,home,team):
    second=other_model(db);arrange([[team.chips]],home,flow='/api/v1/research-flows/event-postclose');x=one(team.chips);both=['event-preopen','event-postclose'];assert {k:sorted(v) for k,v in x['shared_by'].items()}=={k:sorted(both) for k in ('prompt','data','route')}
    r=put(team.chips,flow_settings=[{'flow':'event-preopen','step':team.chips,'data':['market','news'],'route':route(second)}]);assert r['saved']==['flow_settings'] and r['flow_drafts']==[{'id':'event-preopen','name':'盤前研究','version':3}]
    assert sorted(r['shared_by']['data'])==sorted(both)   # a draft changes nothing yet
    vid=client().get(FLOW+'/editor').json()['draft']['id'];assert activate(vid,confirm=True).status_code==200;use('role:'+team.chips,draft('role:'+team.chips,scope='event-preopen'))
    x=one(team.chips);assert x['shared_by']=={'prompt':['event-postclose'],'data':['event-postclose'],'route':['event-postclose']} and {f['id']:f['steps'][0]['own'] for f in x['flows']}=={'event-preopen':{'prompt':True,'data':True,'route':True},'event-postclose':{'prompt':False,'data':False,'route':False}}
    put(team.chips,data=['flows'],route=route(home.id,think=True));db.expire_all();jobs=lambda flow:by_step(start(db,flow));p=jobs('event-preopen')[team.chips].payload;q=jobs('event-postclose')[team.chips].payload
    assert (p['role']['data'],p['route']['local_provider_id'],q['role']['data'],q['route']['local_provider_id'],q['route']['think'])==(['market','news'],second,['flows'],home.id,True)
    assert put(team.chips,flow_settings=[{'flow':'event-preopen','step':team.chips,'data':None,'route':route(home.id,think=True)}])['flow_drafts'];d=client().get(FLOW+'/editor').json()['draft']['layout'];assert team.chips not in d['data'] and team.chips not in d['routes']   # the same as the shared one is no setting of its own
    assert put(team.chips,ok=False,flow_settings=[{'flow':'event-usclose','step':team.chips,'data':['market']}]).status_code==404


def test_the_model_of_a_built_in_role_goes_along_in_the_flows_that_follow_it(db,people,home):
    second=other_model(db);routes=lambda f:(db.expire_all(),db.get(WorkflowEvent,f).config['agent_routes'])[1];put('A6',route=route(home.id));put('A3',route=route(home.id));assert set(one('A3')['shared_by']['route'])=={'event-holiday','event-preopen','event-postclose'}
    put('A3',flow_settings=[{'flow':'event-postclose','step':'digest','route':route(second)}]);assert set(one('A3')['shared_by']['route'])=={'event-holiday','event-preopen'} and routes('event-postclose')['A3']['local_provider_id']==second
    put('A3',route=route(home.id,think=True));assert routes('event-preopen')['A3']==route(home.id,think=True) and routes('event-postclose')['A3']['local_provider_id']==second   # what the previous release reads
    arrange([['digest']],home,routes={'digest':route(home.id),'report':route(home.id)});assert L.current(db,db.get(WorkflowEvent,'event-preopen'))['routes']=={};put('A6',route=route(second));assert routes('event-preopen')['A6']['local_provider_id']==second and by_step(start(db))['report'].payload['route']['local_provider_id']==second
    put('A3',flow_settings=[{'flow':'event-postclose','step':'digest','route':None}]);assert routes('event-postclose')['A3']==route(home.id,think=True) and set(one('A3')['shared_by']['route'])=={'event-holiday','event-preopen','event-postclose'}


# ---------- new texts and a flow ----------

def test_a_new_role_needs_its_text_in_use_first(db,people,home):
    rid=role(home,'產業分析師',use=False);x=one(rid);assert not x['ready'] and x['prompts'][0]['scopes'][0]['active'] is None and x['prompts'][0]['scopes'][0]['draft']['version']==1
    first=x['prompts'][0]['text'];assert client().delete(f'/api/v1/prompts/role:{rid}/draft').status_code==200 and '沒有可以使用的 prompt' in arrange([[rid]],home,ok=False).text and put(rid,prompts=[{'id':'role:'+rid,'text':first}])['saved']==['prompts']   # its first text again
    r=arrange([[rid]],home,ok=False);d=r.json()['detail'];assert r.status_code==409 and '產業分析師' in d['message'] and len(d['needs_prompts'])==1;vid=client().get(FLOW+'/editor').json()['draft']['id']
    offered=client().get(FLOW+'/editor').json()['check']['drafts'];assert [(o['name'],o['required'],o['passed'],o['trial'],o['also']) for o in offered]==[('產業分析師',True,False,None,[])]
    r=activate(vid,prompts=d['needs_prompts']);assert r.status_code==409 and r.json()['detail']['needs_confirm'] and '還沒有試跑' in r.text and not one(rid)['ready'] and activate(vid,confirm=True).status_code==409
    r=activate(vid,prompts=d['needs_prompts'],confirm=True);assert r.status_code==200 and r.json()['prompts'][0]['prompt']=='role:'+rid and one(rid)['ready'] and client().get(FLOW+'/editor').json()['check']['drafts']==[]
    assert client().post(f'/api/v1/prompts/role:{rid}/default',json={}).status_code==409


def test_texts_that_wait_are_offered_and_nothing_is_used_unasked(db,people,home,team):
    shared=draft('role:'+team.chips);mine=draft('digest','你是財經新聞編輯，只選一件最重要的事。',scope='event-preopen');arrange([[team.chips]],home,flow='/api/v1/research-flows/event-postclose')
    offered={o['version_id']:o for o in client().get(FLOW+'/editor').json()['check']['drafts']};assert set(offered)=={shared['id'],mine['id']} and [x['id'] for x in offered[shared['id']]['also']]==['event-postclose'] and offered[mine['id']]['also']==[] and not any(o['required'] for o in offered.values())
    row=arrange([['digest'],[team.chips]],home);db.expire_all();assert row['version']==3 and db.get(PromptVersion,shared['id']).status==db.get(PromptVersion,mine['id']).status=='draft'
    use('role:'+team.chips,draft('role:'+team.chips,'只看投信的方向，其他都不看。',scope='event-preopen'));assert {o['version_id'] for o in client().get(FLOW+'/editor').json()['check']['drafts']}=={mine['id']}   # the shared one changes nothing here any more
    assert activate(row['id'],prompts=['gone']).status_code==409


def test_a_text_that_passes_with_the_whole_flow_has_passed(db,people,home,team):
    good=draft('role:'+team.industry,PROMPT+'先說電子。');bad=draft('role:'+team.chips);home.says={'籌碼':{'summary':'外資買超最強'}};home.asked.clear();r=tried(db).result
    assert any('先說電子' in x.system for x in home.asked) and {x['step']:x['draft'] for x in r['steps'] if x['kind']=='ai'}[team.industry]==good['id'];blocked=next(x for x in r['steps'] if x['step']==team.chips);assert blocked['words']==['最強'] and '數字與排名' in blocked['rule'] and '外資買超最強' in blocked['text']
    offered={o['version_id']:o for o in client().get(FLOW+'/editor').json()['check']['drafts']};assert offered[good['id']]['passed'] and offered[good['id']]['trial']['status']=='passed' and not offered[bad['id']]['passed'] and '最強' in offered[bad['id']]['trial']['why']
    assert client().post(f"/api/v1/prompts/role:{team.industry}/versions/{good['id']}/activate",json={}).status_code==200   # without a trial of its own
    again=draft('role:'+team.chips,NEW+'再改一次。');assert again['trial']['outdated'] and not again['passed']


# ---------- why there was no answer ----------

def test_a_refused_answer_can_be_read_with_what_was_wrong(db,people,home):
    home.says={'report':{'summary':'電子股是今天最強的族群'}};jobs=start(db,manual=False,stamp=now(),due=Due(now(),False));work(db);step=next(x for x in view(db,jobs)['steps'] if x['id']=='report');tried_=step['attempts'][-1]
    assert step['state']=='fallback' and '電子股是今天最強的族群' in tried_['said'] and tried_['words']==['最強'] and tried_['rule'].startswith('數字與排名') and tried_['check']=='invalid_claims'
    row=db.get(Report,by_step(jobs)['report'].result['report_id']);stored=json.dumps([row.evidence,row.content,row.llm_result,by_step(jobs)['report'].result],ensure_ascii=False);assert '電子股是今天最強' not in stored and row.evidence['route_attempts'][0]['why']
    from app import research_runs as R
    other=next(x for x in R.one_run(db,jobs[0].payload['run_id'],'second')['steps'] if x['id']=='report');assert 'said' not in other['attempts'][-1] and other['attempts'][-1]['why']   # it is about the watchlist of the owner
    from app.retention import cleanup
    db.scalar(select(StepResult).where(StepResult.step=='report')).created_at=now()-timedelta(days=4000);db.commit();cleanup(db);db.commit();assert db.scalar(select(StepResult).where(StepResult.step=='report')) is None


def test_the_text_of_the_model_stays_out_of_everything_else(db,people,home):
    home.says={'digest':{'summary':'台積電是第一名'}};start(db);work(db);facts=json.dumps([x.payload for x in db.scalars(select(Fact).where(Fact.dataset=='global_event_digest'))],ensure_ascii=False);assert '第一名' in facts and '台積電是第一名' not in facts
    try:llm_routing.analyze_routed('A3',{'items':[{'id':'a','title':'x'}]},route=route(home.id),system_prompt='新聞編輯')
    except ValueError as exc:assert 'said' not in exc.attempts[-1] and exc.attempts[-1]['check']=='invalid_claims'


def sent(db,flow='event-preopen'):return next(x for x in flows(db,'owner')['flows'] if x['id']==flow)['last_sent']


def test_whether_the_last_message_was_written_by_a_model(db,people,home,monkeypatch):
    monkeypatch.setattr('app.worker.send_outbox',lambda oid:{'status':'sent','parts':1});assert sent(db) is None;begin=now()
    def one_start(n,late=False):
        stamp=begin+timedelta(minutes=n);ids=dispatch_event(db,SimpleNamespace(id=f's{n}',event_id='event-preopen',timezone='Asia/Taipei',time='05:05'),stamp,due=Due(stamp,False));db.commit();jobs=[db.get(Job,x) for x in ids]
        for j in jobs if late else ():j.payload={**j.payload,**({'allow_partial_after':begin.isoformat()} if j.kind=='send_report' else {})}
        db.commit()
        for queue in ('monitor',) if late else ('research','monitor'):work(db,queue=queue)
        return jobs
    jobs=one_start(0);assert sent(db)|{'at':''}=={'at':'','run_id':jobs[0].payload['run_id'],'report_id':by_step(jobs)['report'].result['report_id'],'expected':True,'ai':True,'why':'','rule':'','words':[]}
    home.says={'report':{'summary':'電子股是今天最強的族群'}};one_start(1);x=sent(db);assert not x['ai'] and x['words']==['最強'] and '最強' in x['why'] and x['rule'].startswith('數字與排名') and x['report_id']
    assert next(f for f in flows(db,'second')['flows'] if f['id']=='event-preopen')['last_sent']['words']==[]
    one_start(2,late=True);assert sent(db)['why']=='寄出的時候「綜合研判」還沒有完成' and not sent(db)['ai'];work(db)
    db.get(Agent,'A6').enabled=False;db.commit();one_start(3);assert sent(db)['why']=='「綜合研判」的角色已經關閉' and not sent(db)['expected']   # nobody has to look into that
    db.get(Agent,'A6').enabled=True
    for x in db.scalars(select(WorkflowEvent)):x.config={**x.config,'agent_routes':{}}
    db.commit();one_start(4);assert sent(db)['why']=='沒有問模型' and not sent(db)['expected']   # nor into AI that is off


# ---------- how far a trial is ----------

def test_a_trial_says_what_it_is_doing_and_can_be_stopped(db,people,home,team,monkeypatch):
    c=client();seen=[];clock=itertools.count(10,5);monkeypatch.setattr(progress,'monotonic',lambda:next(clock))   # it looks every time
    def look(question):
        x=c.get(TRIALS+'/current').json()['trial'];seen.append(x)
        if len(seen)==2:assert c.post(f"{TRIALS}/{x['id']}/cancel").json()['state']=='stopping'
        return {}
    home.says={k:look for k in ('新聞編輯','產業分析師','籌碼分析師')};home.asked.clear();jid=c.post(FLOW+'/trial',json={}).json()['job_id'];assert c.get(f'{TRIALS}/{jid}').json()['state']=='waiting' and run_one('backtest');db.expire_all()
    assert [(x['state'],x['step']['name'],x['step']['number'],x['step']['of'],x['mine']) for x in seen[:2]]==[('running','事件整理',1,5,True),('running','產業分析師',2,5,True)] and seen[1]['seconds']>=seen[1]['step']['seconds']>=0 and [s['status'] for s in seen[1]['result']['steps']]==['passed','passed']
    x=c.get(f'{TRIALS}/{jid}').json();assert x['state']=='cancelled' and x['message']=='已取消' and x['step'] is None and len(home.asked)<=3 and c.get(TRIALS+'/current').json()['trial'] is None and c.post(f'{TRIALS}/{jid}/cancel').status_code==409
    assert {u.status for u in db.scalars(select(Usage))}<={'ok','cancelled'} and c.get(f'{TRIALS}/{db.scalar(select(Job.id).where(Job.kind!="flow_trial").limit(1)) or "x"}').status_code==404


def test_a_trial_that_has_not_begun_is_gone_at_once_and_its_result_is_private(db,people,home,team):
    c=client();jid=c.post(FLOW+'/trial',json={}).json()['job_id'];assert c.post(f'{TRIALS}/{jid}/cancel').json()['state']=='cancelled' and not run_one('backtest')
    draft('role:'+team.chips);jid=c.post(f'/api/v1/prompts/role:{team.chips}/trial',json={}).json()['job_id'];assert run_one('backtest');db.expire_all();job=db.get(Job,jid);x=progress.view(job,'owner');assert x['state']=='done' and x['prompt']=='role:'+team.chips and x['result']['draft']['status']=='passed' and progress.view(job,'second')['result'] is None


def test_the_first_text_of_a_role_is_tried_alone(db,people,home):
    rid=role(home,'產業分析師',use=False);c=client();assert c.get(f'/api/v1/prompts/role:{rid}/trial').json()['calls']==1;home.asked.clear();jid=c.post(f'/api/v1/prompts/role:{rid}/trial',json={}).json()['job_id'];assert run_one('backtest');db.expire_all()
    r=db.get(Job,jid).result;assert len(home.asked)==1 and r['draft']['status']=='passed' and r['active'] is None and one(rid)['prompts'][0]['scopes'][0]['draft']['passed']


def test_an_answer_is_read_piece_by_piece_and_given_up_halfway():
    parts=[{'message':{'content':'{"a"','thinking':'嗯'}},{'message':{'content':':1}'}},{'message':{'content':''},'done':True,'done_reason':'stop','eval_count':7}];asked=[]
    def reply(request):asked.append(json.loads(request.content));return httpx.Response(200,text='\n'.join(json.dumps(x) for x in parts))
    with httpx.Client(transport=httpx.MockTransport(reply)) as http:
        r=llm.in_pieces(http,'http://x/api/chat',{},{'model':'m','stream':False},5,lambda:False);assert llm.normalize('ollama',r.json())==('{"a":1}',0,7,False) and r.json()['message']['thinking']=='嗯' and asked[0]['stream'] is True
        said=[]
        try:llm.in_pieces(http,'http://x/api/chat',{},{},5,lambda:said.append(1) or len(said)>1)
        except llm.Stopped as exc:assert exc.status=='cancelled' and len(said)==2
        else:raise AssertionError('went on')
