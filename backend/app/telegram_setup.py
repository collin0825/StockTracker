"""Connecting Telegram without BotFather (docs/telegram.md).

An administrator makes one *setup bot* by hand. Every other bot, the shared alert bot and each
person's own, is then created through Telegram's managed bots: open a one-time link from the
website, confirm in Telegram, press Start in the new bot. Telegram requires that confirmation from
the person; it cannot be done for them.

    link ──/start code──▶ create ──managed_bot update──▶ start ──first message arrives──▶ done

A new bot replaces the old settings only after its first message was delivered, so notifications
never stop half-way. The setup bot can read the token of every bot it made: its token exists only
encrypted in the database and is never given to the host watchdog.
"""
import hashlib
import secrets
from datetime import datetime,timedelta
from sqlalchemy import select
from .credentials import seal,unseal
from .db import now,transaction
from .models import AppSetting
from .telegram import TelegramError,call,check_token,drop_legacy,key_for,recipients,send_text

MANAGER,ALERTS,LISTENER='telegram_manager','telegram_alerts','telegram_listener'
PURPOSES=('personal','alerts','join')   # own bot · create the alert bot · receive from the existing alert bot
LINK_MINUTES,FINISH_MINUTES=15,60
BUTTON='建立我的機器人'


def _key(purpose,user_id):return f'tg_setup:{purpose}:{user_id}'
def _hash(code):return hashlib.sha256(code.encode()).hexdigest()
def _open(value):return value.get('expires_at','')>now().isoformat()


def read(db,key,lock=False):
    row=db.get(AppSetting,key,with_for_update=lock,populate_existing=lock);return dict(row.value) if row else {}


def write(db,key,value):
    row=db.get(AppSetting,key)
    if row:row.value=value
    else:db.add(AppSetting(key=key,value=value))
    db.flush()


def remove(db,key):
    row=db.get(AppSetting,key)
    if row:db.delete(row);db.flush()


def token_of(value):return unseal(value['encrypted_token']) if value.get('encrypted_token') else ''

# ---------- the two shared bots ----------


def save_manager(db,token):
    """Checks the token and switches bot management on; the administrator needs nothing but /newbot."""
    check_token(token);bot=call(token,'getMe')
    if not bot.get('can_manage_bots'):
        try:call(token,'setMySettings',{'can_manage_bots':True})
        except TelegramError:pass
        bot=call(token,'getMe')
    if not bot.get('can_manage_bots'):raise ValueError('這個 bot 還不能建立其他 bot。請在 BotFather 開啟它的設定，打開「Bot Management Mode」後再試一次')
    if read(db,ALERTS).get('bot_id')==bot['id']:raise ValueError('開通用 bot 不能和告警 bot 是同一個，請另外建立一個')
    write(db,MANAGER,{'encrypted_token':seal(token),'username':bot.get('username',''),'bot_id':bot['id']})


def save_alert_bot(db,token):
    """The manual way. Administrators then connect with a link of this bot."""
    check_token(token);bot=call(token,'getMe')
    if read(db,MANAGER).get('bot_id')==bot['id']:raise ValueError('告警 bot 不能和開通用 bot 是同一個，請另外建立一個')
    old=read(db,ALERTS,lock=True);people=old.get('people',{}) if old.get('bot_id')==bot['id'] else {}
    write(db,ALERTS,{'encrypted_token':seal(token),'username':bot.get('username',''),'bot_id':bot['id'],'people':people})


def alert_recipients(db):
    """[(user id, configuration)] for system alerts: the alert bot for administrators connected to it,
    their own bot for the others, so nobody stops receiving alerts before they switched."""
    from .core.models import User
    alerts=read(db,ALERTS);people=alerts.get('people',{})
    try:token=token_of(alerts)
    except ValueError:token=''
    if not token:people={}
    admins=set(db.scalars(select(User.id).where(User.role=='admin',User.active.is_(True))))
    shared=[(uid,{'token':token,'chat_id':p['chat_id'],'system_alert_level':p.get('level','warning'),'runs':p.get('runs','all')}) for uid,p in people.items() if uid in admins]
    return shared+[(uid,c) for uid,c in recipients(db,'system_alerts') if uid not in people]


def alert_route(db,user_id):
    """How this administrator receives alerts now, or None."""
    return next((config for uid,config in alert_recipients(db) if uid==user_id),None)

# ---------- one connection, seen from the website ----------


def begin(db,user,purpose):
    shared=read(db,ALERTS if purpose=='join' else MANAGER)
    if not shared.get('encrypted_token'):raise ValueError('請先建立告警 bot' if purpose=='join' else '系統管理員還沒有設定開通用 bot')
    code=secrets.token_urlsafe(24);value={'code_hash':_hash(code),'stage':'link','bot':shared['username'],'expires_at':(now()+timedelta(minutes=LINK_MINUTES)).isoformat()}
    write(db,_key(purpose,user.id),value)
    return {**state(db,user.id,purpose),'link':f"https://t.me/{shared['username']}?start={code}"}


def state(db,user_id,purpose):
    value=read(db,_key(purpose,user_id))
    if not value or value['stage']!='done' and not _open(value):return {'stage':'none','expired':bool(value)}
    return {k:value.get(k) for k in ('stage','bot','username','telegram_name','expires_at')}


def cancel(db,user_id,purpose):remove(db,_key(purpose,user_id))

# ---------- the same connection, seen from Telegram ----------


def handle(kind,token,update):
    """One update of the setup bot ('manager') or the alert bot ('alerts'). Safe to receive twice."""
    message=update.get('message') or {};sender=message.get('from') or {}
    if kind=='manager' and update.get('managed_bot'):return created(token,update['managed_bot']['user'],update['managed_bot']['bot'])
    if message.get('chat',{}).get('type')!='private' or sender.get('is_bot') or not sender.get('id'):return
    if kind=='manager' and message.get('managed_bot_created'):return created(token,sender,message['managed_bot_created']['bot'])
    text=(message.get('text') or '').split()
    if text and text[0]=='/start':return started(kind,token,sender,text[1] if len(text)>1 else '')


def _rows(db,stage):
    return [r for r in db.scalars(select(AppSetting).where(AppSetting.key.like('tg\\_setup:%')).order_by(AppSetting.key).with_for_update()) if r.value.get('stage')==stage and _open(r.value)]


def _account(db,key):
    """(purpose, user) while the account may still do this."""
    from .core.models import User
    _,purpose,uid=key.split(':',2);user=db.get(User,uid)
    return purpose,user if user and user.active and (purpose=='personal' or user.role=='admin') else None


def started(kind,token,sender,code):
    chat=str(sender['id']);name=' '.join(x for x in (sender.get('first_name'),sender.get('last_name')) if x)[:60] or sender.get('username','')
    def say(text,**extra):call(token,'sendMessage',{'chat_id':chat,'text':text,**extra})
    with transaction() as db:
        wanted=('join',) if kind=='alerts' else ('personal','alerts')
        row=next((r for r in _rows(db,'link') if code and r.value['code_hash']==_hash(code) and r.key.split(':')[1] in wanted),None)
        purpose,user=_account(db,row.key) if row else ('',None)
        if not code and kind=='alerts' and any(p['chat_id']==chat for p in read(db,ALERTS).get('people',{}).values()):return  # Start of a bot that is already connected
        if not user:reply=('這個連結已經用過或過期了。請回到 Wealth OS 網站重新按「連接」。' if code else '請從 Wealth OS 網站的「我的 Telegram」按「連接」，會帶你回到這裡。',{})
        elif purpose=='join':
            alerts=read(db,ALERTS,lock=True);before=alerts.get('people',{}).get(user.id,{});alerts['people']={**alerts.get('people',{}),user.id:{'chat_id':chat,'name':name,'level':before.get('level','warning'),'runs':before.get('runs','all')}}
            write(db,ALERTS,alerts);row.value={'stage':'done','username':alerts['username'],'telegram_name':name}
            reply=(f'已連接。Wealth OS 的系統告警會送到這裡（帳號：{user.display_name or user.username}）。',{})
        else:
            suggested=('WealthOS_alert_' if purpose=='alerts' else 'WealthOS_')+secrets.token_hex(3)+'_bot';title='Wealth OS 系統告警' if purpose=='alerts' else 'Wealth OS'
            row.value={**row.value,'code_hash':'','stage':'create','telegram_id':sender['id'],'telegram_name':name,'suggested':suggested,'expires_at':(now()+timedelta(minutes=FINISH_MINUTES)).isoformat()}
            what='系統告警專用的機器人' if purpose=='alerts' else '你專屬的機器人'
            reply=(f'你正在為 Wealth OS 帳號「{user.display_name or user.username}」建立{what}。\n\n請按下方的「{BUTTON}」，名稱可以直接使用建議的，再按確認。\n\n如果這不是你本人的帳號，請不要繼續。',
                   {'reply_markup':{'keyboard':[[{'text':BUTTON,'request_managed_bot':{'request_id':secrets.randbelow(2**31-1)+1,'suggested_name':title,'suggested_username':suggested}}]],'resize_keyboard':True,'one_time_keyboard':True}})
    say(reply[0],**reply[1])


def created(token,owner,bot):
    """Telegram reports a new managed bot (twice: as an update and as a message), or a changed token."""
    with transaction() as db:
        rows=[r for r in _rows(db,'create') if r.value.get('telegram_id')==owner['id']]
        row=next((r for r in rows if r.value['suggested'].lower()==bot.get('username','').lower()),rows[0] if len(rows)==1 else None)
        key=row.key if row else '';known='' if row else _known(db,bot['id'])
    if not key and not known:return
    fresh=call(token,'getManagedBotToken',{'user_id':bot['id']});check_token(fresh)
    if known:
        with transaction() as db:
            value=read(db,known,lock=True)
            if value.get('bot_id')==bot['id']:write(db,known,{**value,'encrypted_token':seal(fresh)})
        return
    if key.split(':')[1]=='personal':
        try:call(token,'setManagedBotAccessSettings',{'user_id':bot['id'],'is_access_restricted':True})  # strangers cannot even open it
        except TelegramError:pass
    with transaction() as db:
        value=read(db,key,lock=True)
        if value.get('stage')!='create':return
        write(db,key,{**value,'stage':'start','username':bot['username'],'bot_id':bot['id'],'encrypted_token':seal(fresh),'expires_at':(now()+timedelta(minutes=FINISH_MINUTES)).isoformat()})
    call(token,'sendMessage',{'chat_id':str(owner['id']),'text':f"@{bot['username']} 建立好了。\n\n最後一步：打開 https://t.me/{bot['username']} 按「開始」，收到訊息就完成了。",'reply_markup':{'remove_keyboard':True}})


def _known(db,bot_id):
    if read(db,ALERTS).get('bot_id')==bot_id:return ALERTS
    return next((r.key for r in db.scalars(select(AppSetting).where(AppSetting.key.like('telegram:%'))) if r.value.get('bot_id')==bot_id),'')


def finish_waiting():
    """A bot cannot write first; the first message that gets through means Start was pressed."""
    with transaction() as db:waiting=[(r.key,dict(r.value)) for r in _rows(db,'start')]
    for key,value in waiting:
        purpose=key.split(':')[1];config={'token':token_of(value),'chat_id':str(value['telegram_id'])}
        try:send_text(config,'連接完成。Wealth OS 的系統告警會送到這裡。' if purpose=='alerts' else '連接完成。Wealth OS 的報告和提醒會送到這裡，在網站的「我的 Telegram」可以選擇要收哪些。\n\n也可以直接在這裡記帳，例如傳：午餐 120')
        except TelegramError:continue
        with transaction() as db:
            current=read(db,key,lock=True);purpose,user=_account(db,key)
            if current.get('stage')!='start' or current.get('bot_id')!=value['bot_id']:continue
            if not user:remove(db,key);continue
            _apply(db,purpose,user,current)
            write(db,key,{'stage':'done','username':current['username'],'telegram_name':current['telegram_name']})


def _apply(db,purpose,user,value):
    chat=str(value['telegram_id']);bot={k:value[k] for k in ('encrypted_token','username','bot_id')}
    if purpose=='alerts':return write(db,ALERTS,{**bot,'people':{user.id:{'chat_id':chat,'name':value['telegram_name'],'level':'warning'}}})
    old=read(db,key_for(user.id),lock=True);old.pop('last_check',None)
    write(db,key_for(user.id),{**old,**bot,'chat_id':chat,'chat_name':value['telegram_name'],'enabled':True,'managed':True,'ignore_env_token':False})
    drop_legacy(db,user.id)
