"""Connecting Telegram without BotFather, against a small fake of the Bot API."""
from datetime import timedelta
import pytest
from cryptography.fernet import Fernet
from app import telegram,telegram_listener,telegram_setup as setup
from app.config import settings
from app.core import alerts
from app.core.auth import delete_user
from app.credentials import seal
from app.db import now
from app.models import AppSetting
from app.telegram import TelegramError
from test_auth import H,make_user,signed_in as login
from test_telegram_alerts import alert,bot

real=pytest.mark.real_auth
SETUP_TOKEN='111111111:'+'s'*30
PASS='owner-test-passphrase'


class Telegram:
    """Bots by token; a person receives a message of a bot only after pressing Start in it."""
    def __init__(self):
        self.bots={SETUP_TOKEN:{'id':111111111,'username':'WealthSetupBot','can_manage_bots':False}};self.started=set();self.sent=[];self.calls=[];self.updates={}
    def call(self,token,method,payload=None,photo=None,timeout=None):
        payload=payload or {};self.calls.append((method,payload))
        if token not in self.bots:raise TelegramError('Telegram：Bot Token 無效',401)
        me=self.bots[token]
        if method=='getMe':return dict(me)
        if method=='setMySettings':me.update(payload);return True
        if method=='getManagedBotToken':return next(t for t,b in self.bots.items() if b['id']==payload['user_id'])
        if method=='setManagedBotAccessSettings':return True
        if method=='getUpdates':return [u for u in self.updates.get(token,[]) if u['update_id']>=payload['offset']]
        if method=='sendMessage':
            if (me['id'],payload['chat_id']) not in self.started:raise TelegramError('Telegram：Bot 無法存取這個對話',403)
            self.sent.append((me['username'],payload['chat_id'],payload['text'],payload.get('reply_markup')));return {'message_id':len(self.sent)}
        raise AssertionError(method)
    def start(self,kind,token,person,link=''):
        """The person opens a t.me link and presses Start."""
        self.started.add((self.bots[token]['id'],str(person)))
        setup.handle(kind,token,{'update_id':1,'message':{'chat':{'id':person,'type':'private'},'from':{'id':person,'first_name':'小明'},'text':('/start '+link.split('start=')[-1]).strip()}})
    def confirm(self,person,username=None):
        """The person presses the button and confirms: Telegram makes the bot and tells the setup bot twice."""
        button=self.sent[-1][3]['keyboard'][0][0]['request_managed_bot'];number=222000000+len(self.bots);token=f'{number}:'+'m'*30
        self.bots[token]={'id':number,'username':username or button['suggested_username']}
        user={'id':person,'first_name':'小明'};made={k:self.bots[token][k] for k in ('id','username')}
        setup.handle('manager',SETUP_TOKEN,{'update_id':2,'managed_bot':{'user':user,'bot':made}})
        setup.handle('manager',SETUP_TOKEN,{'update_id':3,'message':{'chat':{'id':person,'type':'private'},'from':user,'managed_bot_created':{'bot':made}}})
        return token


@pytest.fixture
def tg(monkeypatch):
    monkeypatch.setattr(settings(),'credential_encryption_key',Fernet.generate_key().decode())
    fake=Telegram()
    for module in (telegram,setup,telegram_listener):monkeypatch.setattr(module,'call',fake.call)
    return fake


def ready(client):
    r=client.put('/api/v1/system/telegram/manager',json={'bot_token':SETUP_TOKEN},headers=H);assert r.status_code==200,r.text;return r


@real
def test_a_member_connects_without_ever_seeing_a_token(db,tg):
    user=make_user(db,'lily');admin,lily=login('owner',PASS),login('lily')
    assert not lily.get('/api/v1/me/telegram').json()['easy_setup'] and lily.post('/api/v1/me/telegram/connect',headers=H).status_code==422
    saved=ready(admin);assert SETUP_TOKEN not in saved.text and ('setMySettings',{'can_manage_bots':True}) in tg.calls
    link=lily.post('/api/v1/me/telegram/connect',headers=H).json();assert link['stage']=='link' and link['link'].startswith('https://t.me/WealthSetupBot?start=')
    code=link['link'].split('start=')[1];db.expire_all();assert code not in str([r.value for r in db.query(AppSetting)])  # only its hash is kept
    tg.start('manager',SETUP_TOKEN,42,link['link'])
    assert 'lily' in tg.sent[-1][2] and lily.get('/api/v1/me/telegram').json()['connect']['stage']=='create'
    token=tg.confirm(42);seen=lily.get('/api/v1/me/telegram').json()
    assert seen['connect']['stage']=='start' and not seen['enabled'] and ('setManagedBotAccessSettings',{'user_id':tg.bots[token]['id'],'is_access_restricted':True}) in tg.calls
    setup.finish_waiting();assert lily.get('/api/v1/me/telegram').json()['connect']['stage']=='start'  # Start not pressed yet
    tg.started.add((tg.bots[token]['id'],'42'));setup.finish_waiting();setup.finish_waiting()
    seen=lily.get('/api/v1/me/telegram');assert seen.json()['enabled'] and seen.json()['chat_id']=='42' and seen.json()['managed'] and token not in seen.text
    assert [s for s in tg.sent if s[0]==tg.bots[token]['username']]==[(tg.bots[token]['username'],'42',tg.sent[-1][2],None)]
    db.expire_all();assert telegram.configuration(db,user.id)['token']==token and not telegram.configuration(db,'owner')['token']


@real
def test_link_works_once_for_a_short_time_and_only_in_private(db,tg):
    make_user(db,'mona');admin,mona=login('owner',PASS),login('mona');ready(admin)
    link=mona.post('/api/v1/me/telegram/connect',headers=H).json()['link']
    setup.handle('manager',SETUP_TOKEN,{'update_id':1,'message':{'chat':{'id':-5,'type':'group'},'from':{'id':42},'text':'/start '+link.split('start=')[1]}});assert not tg.sent
    tg.start('manager',SETUP_TOKEN,42,link);tg.start('manager',SETUP_TOKEN,666,link)
    assert '已經用過或過期' in tg.sent[-1][2] and tg.sent[-1][1]=='666' and mona.get('/api/v1/me/telegram').json()['connect']['telegram_name']=='小明'
    tg.start('manager',SETUP_TOKEN,777);assert '從 Wealth OS 網站' in tg.sent[-1][2]
    old=mona.post('/api/v1/me/telegram/connect',headers=H).json()['link'];new=mona.post('/api/v1/me/telegram/connect',headers=H).json()['link']
    tg.start('manager',SETUP_TOKEN,42,old);assert '過期' in tg.sent[-1][2]  # a newer link replaces the older one
    row=db.get(AppSetting,setup._key('personal',mona.get('/api/v1/auth/me').json()['id']),populate_existing=True);row.value={**row.value,'expires_at':(now()-timedelta(seconds=1)).isoformat()};db.commit()
    tg.start('manager',SETUP_TOKEN,42,new);assert '過期' in tg.sent[-1][2] and mona.get('/api/v1/me/telegram').json()['connect']=={'stage':'none','expired':True}


@real
def test_someone_elses_new_bot_is_ignored_and_the_old_bot_stays_until_done(db,tg):
    user=make_user(db,'nora');old=bot(db,user.id,'9');admin,nora=login('owner',PASS),login('nora');ready(admin)
    tg.start('manager',SETUP_TOKEN,42,nora.post('/api/v1/me/telegram/connect',headers=H).json()['link'])
    setup.handle('manager',SETUP_TOKEN,{'update_id':9,'managed_bot':{'user':{'id':666},'bot':{'id':5,'username':'evil_bot'}}})
    assert nora.get('/api/v1/me/telegram').json()['connect']['stage']=='create'
    token=tg.confirm(42,'MyOwnNameBot');db.expire_all()  # the suggested name may be changed
    assert telegram.configuration(db,user.id)['token']==old
    tg.started.add((tg.bots[token]['id'],'42'));setup.finish_waiting();db.expire_all()
    config=telegram.configuration(db,user.id);assert (config['token'],config['chat_id'],config['bot_username'])==(token,'42','MyOwnNameBot')
    # Telegram reports a token that was replaced later.
    fresh=tg.bots.pop(token);tg.bots['222999999:'+'n'*30]=fresh
    setup.handle('manager',SETUP_TOKEN,{'update_id':10,'managed_bot':{'user':{'id':42},'bot':{k:fresh[k] for k in ('id','username')}}});db.expire_all()
    assert telegram.configuration(db,user.id)['token']=='222999999:'+'n'*30


@real
def test_alerts_move_to_their_own_bot_one_administrator_at_a_time(db,tg):
    second=make_user(db,'otto','admin');member=make_user(db,'pia');mine=bot(db,'owner','1');theirs=bot(db,second.id,'2');bot(db,member.id,'3')
    owner,otto,pia=login('owner',PASS),login('otto'),login('pia');ready(owner)
    assert pia.get('/api/v1/system/telegram').status_code==403 and pia.post('/api/v1/system/telegram/connect',json={'purpose':'alerts'},headers=H).status_code==403
    tg.start('manager',SETUP_TOKEN,42,owner.post('/api/v1/system/telegram/connect',json={'purpose':'alerts'},headers=H).json()['link'])
    shared=tg.confirm(42);db.expire_all();assert {c['token'] for _,c in setup.alert_recipients(db)}=={mine,theirs}
    tg.started.add((tg.bots[shared]['id'],'42'));setup.finish_waiting();db.expire_all()
    assert {(c['token'],c['chat_id']) for _,c in setup.alert_recipients(db)}=={(shared,'42'),(theirs,'2')}
    assert telegram.configuration(db,'owner')['token']==mine  # reports still use the own bot
    assert owner.get('/api/v1/me/telegram').json()['alerts_by_alert_bot'] and not otto.get('/api/v1/me/telegram').json()['alerts_by_alert_bot']
    tg.start('alerts',shared,77,otto.post('/api/v1/system/telegram/connect',json={'purpose':'join'},headers=H).json()['link']);db.expire_all()
    assert sorted(x['chat_id'] for x in alerts.host_recipients())==['42','77'] and {x['token'] for x in alerts.host_recipients()}=={shared}
    before=len(tg.sent);tg.start('alerts',shared,77);assert len(tg.sent)==before  # pressing Start again is not an error
    view=otto.put('/api/v1/system/telegram/alerts/me',json={'level':'info'},headers=H);assert view.json()['alerts']['me']=={'connected':True,'level':'info','runs':'all','chat_name':'小明'} and shared not in view.text
    out=[];alerts.Notifier(fetch=lambda:{'a':alert('Sync','info','來源失敗')},send=lambda c,t:out.append(c['chat_id'])).step();assert out==['77']
    assert owner.post('/api/v1/system/alerts/test',headers=H).status_code==200 and tg.sent[-1][:2]==(tg.bots[shared]['username'],'42')
    # A demoted or deleted administrator stops receiving.
    second.role='member';db.commit();assert [uid for uid,_ in setup.alert_recipients(db)]==['owner']
    delete_user(db,second);db.commit();db.expire_all();assert list(db.get(AppSetting,setup.ALERTS).value['people'])==['owner'] and not db.get(AppSetting,setup._key('join',second.id))
    owner.delete('/api/v1/system/telegram/alerts',headers=H);db.expire_all();assert [c['token'] for _,c in setup.alert_recipients(db)]==[mine]


@real
def test_manual_alert_bot_and_rejected_tokens(db,tg):
    own='333333333:'+'w'*30;tg.bots[own]={'id':333333333,'username':'HandMadeBot'};admin=login('owner',PASS)
    assert admin.put('/api/v1/system/telegram/alerts',json={'bot_token':own},headers=H).json()['alerts']['username']=='HandMadeBot'
    r=admin.put('/api/v1/system/telegram/manager',json={'bot_token':own},headers=H);assert r.status_code==422 and '同一個' in r.json()['detail']
    assert admin.put('/api/v1/system/telegram/manager',json={'bot_token':'444444444:'+'x'*30},headers=H).status_code==422
    tg.start('alerts',own,42,admin.post('/api/v1/system/telegram/connect',json={'purpose':'join'},headers=H).json()['link'])
    assert admin.get('/api/v1/system/telegram').json()['alerts']['me']['connected']


def test_tokens_cannot_be_used_to_redirect_messages():
    from app.core.policy import SESSION,required
    assert SESSION in required('PUT','/api/v1/system/telegram/alerts') and 'admin' in required('POST','/api/v1/system/telegram/connect') and SESSION in required('POST','/api/v1/me/telegram/connect')


def test_listener_reads_each_bot_once_and_survives_errors(db,tg):
    db.add_all([AppSetting(key=setup.MANAGER,value={'encrypted_token':seal(SETUP_TOKEN),'username':'WealthSetupBot','bot_id':1})]);db.commit()
    running={};launched=[];telegram_listener.supervise(running,launched.append);telegram_listener.supervise(running,launched.append);assert [r.kinds for r in launched]==[('manager',)]
    db.expire_all();assert telegram_listener.listening(db)=={'manager':''}
    tg.started.add((111111111,'42'));message=lambda n,text:{'update_id':n,'message':{'chat':{'id':42,'type':'private'},'from':{'id':42,'first_name':'a'},'text':text}}
    tg.updates[SETUP_TOKEN]=[{'update_id':7,'managed_bot':{}},message(8,'/start')];receiver=running[SETUP_TOKEN];receiver.step()  # the broken update is skipped
    assert receiver.offset==9 and len(tg.sent)==1;receiver.step();assert len(tg.sent)==1
    row=db.get(AppSetting,setup.MANAGER);db.delete(row);db.commit();telegram_listener.supervise(running,launched.append);assert not running and receiver.stopped.is_set()
