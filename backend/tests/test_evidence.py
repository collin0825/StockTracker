"""What a model is given to read: news of the last days with their time, a share of every kind when not all of it fits, and
nothing said twice about what is missing."""
import json
from datetime import datetime,timedelta
import pytest
from sqlalchemy import delete,select
from app.db import now
from app.evidence import BEHIND,less,packed_up,ranked,told
from app.models import Event,Fact,Provider,Report,StepResult,TradingDay
from app.modules.compose import data
from app.step_output import unsaid
from app.workflows import build_report
from test_compose import FLOW,ROLES,arrange,by_step,client,home,role,start,states,tried,view,work   # noqa: F401  (fixtures)
from test_research_runs import TPE,people   # noqa: F401

MONDAY=datetime(2026,11,9,5,20,tzinfo=TPE)   # the last session before it closed on Friday, 6 November, at 13:30


def event(db,eid,at,source='cna_finance',seen=None,**kw):db.add(Event(id=eid,source=source,external_key=eid,title='新聞'+eid,summary='內容',url='https://example.com/'+eid,published_at=at,first_seen_at=seen or MONDAY-timedelta(minutes=5),tags=[],**kw))


# ---------- news ----------

def test_only_news_of_the_last_days_and_the_new_ones_first(db):
    friday=lambda h,m=0:datetime(2026,11,6,h,m,tzinfo=TPE)
    event(db,'before-close',friday(13));event(db,'after-close',friday(14));event(db,'weekend',datetime(2026,11,8,9,tzinfo=TPE));event(db,'eight-days',MONDAY-timedelta(days=8));event(db,'future',MONDAY+timedelta(minutes=1))
    event(db,'late-download',datetime(2026,9,1,tzinfo=TPE),'fed_rss');event(db,'no-time',None,'custom',seen=friday(15));event(db,'not-yet-seen',friday(16),seen=MONDAY+timedelta(minutes=1));db.commit()
    got=data.news(db,MONDAY);assert [(x['id'],x['after_last_close']) for x in got]==[('weekend',True),('no-time',True),('after-close',True),('before-close',False)]
    assert got[0]['published_at']=='2026-11-08T09:00+08:00' and got[1]['received_at']=='2026-11-06T15:00+08:00' and 'published_at' not in got[1]
    assert data.occasion(db,MONDAY)=={'date':'2026-11-09','weekday':'星期一','last_close':'2026-11-06 13:30'}
    db.add(TradingDay(date=friday(1).date(),is_open=False));db.commit();assert data.occasion(db,MONDAY)['last_close']=='2026-11-05 13:30' and data.news(db,MONDAY)[-1]['after_last_close'] is True


def test_no_source_fills_the_list_alone(db):
    for i in range(30):event(db,f'w{i:02}',MONDAY-timedelta(hours=1,minutes=i),'cna_world')
    for i in range(3):event(db,f'f{i}',MONDAY-timedelta(hours=9,minutes=i));event(db,f'a{i}',MONDAY-timedelta(hours=10,minutes=i),'twse_announcements');event(db,f'b{i}',MONDAY-timedelta(hours=11,minutes=i),'tpex_announcements')
    db.commit();got=[x['id'] for x in data.news(db,MONDAY)];assert len(got)==20 and got[:6]==['w00','f0','a0','w01','f1','a1'] and {'f2','a2','b0'}<=set(got)


def test_without_news_no_model_is_asked(db,people,home):
    """Not even when old news is there: after a break it would be told as if it had just happened."""
    db.execute(delete(Event));db.add(Event(id='old',source='cna',external_key='old',title='舊聞',summary='',url='https://example.com/old',tags=[],first_seen_at=now()-timedelta(days=19)));db.commit()
    only=role(home,'新聞分析師');both=role(home,'大盤分析師',data=['news','watchlist']);arrange([['digest'],[only,both]],home);home.asked.clear();jobs=start(db);work(db)
    assert [x.name for x in home.asked]==['report'] and [x['summary'] for x in home.asked[0].question['upstream']]==['沒有新的新聞。']*2 and '舊聞' not in json.dumps(home.asked[0].question,ensure_ascii=False)
    run=view(db,jobs);assert states(run)['digest']==states(run)[only]=='ok' and states(run)[both]=='failed'
    text=db.get(Report,by_step(jobs)['report'].result['report_id']).content;assert '【新聞重點】\n沒有新的新聞。' in text and '新聞分析師 沒有新的新聞' in text and 'AI 依已收集' not in text
    assert db.scalar(select(StepResult).where(StepResult.step=='digest')).model==''
    r=tried(db,only='digest').result;assert r['passed'] and r['steps'][0]['why']=='沒有新的新聞，沒有問模型' and r['steps'][0]['output']['summary']=='沒有新的新聞。' and len(home.asked)==1


def test_a_role_with_more_to_read_is_told_that_there_is_no_news(db,home):
    db.execute(delete(Event));db.commit();assert data.collect(db,now(),'owner',['news','market'])==([],['沒有新的新聞'])


def test_every_step_knows_the_day(db,people,home):
    one=role(home,'新聞分析師');arrange([['digest'],[one]],home);home.asked.clear();start(db);work(db)
    assert len(home.asked)==3 and all(x.question['today']['date']==now().astimezone(TPE).date().isoformat() and 'after_last_close' in x.system for x in home.asked)
    assert all('received_at' in x.question['items'][0] and x.question['items'][0]['after_last_close'] is True for x in home.asked[:2])


# ---------- what fits ----------

def items(**counts):return [{'id':f'{t}{i}','type':t} for t,n in counts.items() for i in range(n)]


def test_every_kind_keeps_its_share():
    packed=packed_up({'items':items(market=1,institutions=2,industry=8,watch=4,news=12,strategy_candidate=12)});total=len(packed['items'])
    while len(packed['items'])>27:assert less(packed,0)
    left={t:sum(x['type']==t for x in packed['items']) for t in ('market','institutions','industry','watch','news','strategy_candidate')}
    assert left=={'market':1,'institutions':2,'industry':7,'watch':4,'news':7,'strategy_candidate':6} and packed['omitted_items']==total-27 and packed['left_out']=={'產業籌碼':1,'新聞與公告':5,'策略候選':6}
    assert [x['id'] for x in packed['items'] if x['type']=='strategy_candidate']==[f'strategy_candidate{i}' for i in range(6)]   # the best ones
    while packed['rest']:less(packed,0)
    assert {t:sum(x['type']==t for x in packed['items']) for t in left}=={'market':1,'institutions':2,'industry':4,'watch':2,'news':4,'strategy_candidate':4}
    assert set(told(packed))=={'items','omitted_items'}


def test_the_least_goes_only_after_the_details_of_earlier_results():
    up=[{'role':'甲','summary':'結論','findings':[{'text':'一','evidence_ids':['b']},{'text':'二','evidence_ids':[]}],'counterpoints':['反'],'missing':[]}];packed=packed_up({'upstream':up,'items':[{'id':'b','type':'news'},*items(news=5,market=1)],'keep':1});seen=[]
    while less(packed,1):seen.append((len(packed['items']),packed.get('short',0)))
    assert seen==[(6,0),(6,1),(6,2),(5,2),(4,2),(3,2),(2,2),(1,2),(0,2)] and packed['left_out'][BEHIND]==1 and up[0]['findings'][0]['evidence_ids']==['b']


def test_what_had_to_stay_out_is_in_the_record(db,people,home):
    for i in range(30):db.add(Event(id=f'x{i:02}',source='cna',external_key=f'x{i}',title=f'新聞{i}'*20,summary='內容'*90,url=f'https://example.com/{i}',tags=[],first_seen_at=now()-timedelta(minutes=i+1)))
    db.get(Provider,home.id).max_input_tokens=14000;db.commit();one=role(home,'新聞分析師');arrange([['digest'],[one]],home);jobs=start(db);work(db)
    tried=next(x for x in view(db,jobs)['steps'] if x['id']=='digest')['attempts'][0];assert tried['given']+tried['left_out'][0]['count']==20 and tried['left_out'][0]['name']=='新聞與公告'


# ---------- what is missing ----------

@pytest.mark.parametrize('lines,before,left',[(['具體的管制產品清單與範圍','管制措施對半導體權值股獲利的量化評估','外資期貨部位'],['具體的管制產品清單與範圍。','管制措施對台股半導體權值股獲利的量化評估。'],['外資期貨部位']),(['缺少美股資料','缺少美股資料。','－'],[],['缺少美股資料']),(['營收','營收成長'],[],['營收','營收成長'])])
def test_the_same_is_not_missing_twice(lines,before,left):assert unsaid(lines,before)==left


def test_the_summary_does_not_repeat_what_the_digest_missed(db,people,home):
    home.says={'新聞編輯':{'missing_data':['具體的管制產品清單與範圍。']},'市場研究助理':{'missing_data':['具體的管制產品清單與範圍','外資期貨部位']}};jobs=start(db);work(db)
    row=db.get(Report,by_step(jobs)['report'].result['report_id']);assert row.llm_result['missing_data']==['外資期貨部位'] and '待補資料：外資期貨部位' in row.content
