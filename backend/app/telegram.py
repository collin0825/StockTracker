"""One Telegram bot per person, plus native Bot API calls; no secrets in responses or logs.

Each account keeps its own bot token, chat and choice of messages in app_settings['telegram:<user id>'].
Nobody, administrators included, can read or use another person's bot. TELEGRAM_* in .env is only a
starting value for the system owner (the earliest active admin).
"""
import logging
import re
import httpx
from sqlalchemy import select
from .config import settings
from .credentials import seal,unseal
from .models import AppSetting
from .db import now

class TelegramError(ValueError):
    """Telegram refused, or could not be reached (code 0). The text is safe to show.
    `unsent`: certainly nothing arrived there, so trying again cannot send it twice."""
    def __init__(self,message,code=0,unsent=False):super().__init__(message);self.code=code;self.unsent=unsent or code==429


LEGACY_KEY='telegram'
TOPICS=('reports','budget_alerts','system_alerts','reminders')


def key_for(user_id):return 'telegram:'+user_id


def _env(db,user_id):
    """(token, chat id, enabled) from .env, for the system owner only."""
    s=settings()
    if not (s.telegram_bot_token or s.telegram_chat_id):return '','',False
    from .core.auth import system_owner
    owner=system_owner(db)
    return (s.telegram_bot_token,s.telegram_chat_id,s.telegram_enabled) if owner and owner.id==user_id else ('','',False)


def _token(value,env_token):
    if value.get('encrypted_token'):return unseal(value['encrypted_token'])
    return '' if value.get('ignore_env_token') else env_token


def configuration(db,user_id):
    row=db.get(AppSetting,key_for(user_id)) if user_id else None
    value=row.value if row else {}
    env_token,env_chat,env_enabled=_env(db,user_id) if user_id else ('','',False)
    return {'enabled':value.get('enabled',env_enabled),'include_charts':value.get('include_charts',True),'token':_token(value,env_token),'chat_id':value.get('chat_id',env_chat),
            'last_check':value.get('last_check'),'bot_username':value.get('username',''),'chat_name':value.get('chat_name',''),'managed':bool(value.get('managed')),
            # Bookkeeping by message: on together with the bot unless chosen otherwise; balances only when asked for.
            'chat':value.get('chat',value.get('enabled',env_enabled)),'show_balances':value.get('show_balances',False),'ledger':value.get('ledger',''),'system_alert_level':value.get('system_alert_level','warning'),**{t:value.get(t,True) for t in TOPICS}}


def public_configuration(db,user_id):
    config=configuration(db,user_id)
    return {k:v for k,v in config.items() if k!='token'} | {'token_configured':bool(config['token']),'configured':bool(config['token'] and config['chat_id']),'encryption_ready':bool(settings().credential_encryption_key)}


def ready(config,topic=None):
    return bool(config['enabled'] and config['token'] and config['chat_id'] and (topic is None or config[topic]))


def recipients(db,topic):
    """[(user id, configuration)] of active people whose own bot is on and who want this kind of message."""
    from .core.auth import principal_for
    from .core.models import User
    needs={'reports':'research:read','budget_alerts':'ledger:read','reminders':'ledger:read','system_alerts':'admin'}[topic];found=[]
    for user in db.scalars(select(User).where(User.active.is_(True)).order_by(User.created_at,User.id)):
        if not principal_for(user,'telegram').has(needs):continue
        try:config=configuration(db,user.id)
        except ValueError:continue  # one unreadable token must not silence everyone else
        if ready(config,topic):found.append((user.id,config))
    return found


def chatters(db):
    """[(user id, configuration)] of everyone whose bot also listens: private chats only, never groups."""
    from .core.models import User
    found=[]
    for uid in db.scalars(select(User.id).where(User.active.is_(True)).order_by(User.created_at,User.id)):
        try:config=configuration(db,uid)
        except ValueError:continue
        if config['chat'] and config['token'] and config['chat_id'].isdigit():found.append((uid,config))
    return found


def update_configuration(db,user_id,data):
    row=db.get(AppSetting,key_for(user_id))
    value=dict(row.value) if row else {}
    if data.ledger:
        from .core import spaces
        from .core.auth import principal_for
        from .core.models import User
        space=spaces.resolve(db,principal_for(db.get(User,user_id),'session'),data.ledger)
        if not space or not space.can('add'):raise ValueError('不能記到這本帳')
    env_token,env_chat,_=_env(db,user_id)
    changed=(data.chat_id!=value.get('chat_id',env_chat)) or bool(data.bot_token) or data.clear_token
    value.update(enabled=data.enabled,chat_id=data.chat_id,include_charts=data.include_charts,system_alert_level=data.system_alert_level,show_balances=data.show_balances,**({} if data.chat is None else {'chat':data.chat}),**({} if data.ledger is None else {'ledger':data.ledger}),**{t:getattr(data,t) for t in TOPICS})
    if changed:
        for k in ('chat_name',)+(('username','bot_id','managed') if data.bot_token or data.clear_token else ()):value.pop(k,None)
    if data.clear_token:value.pop('encrypted_token',None);value['ignore_env_token']=True
    if data.bot_token:check_token(data.bot_token);value['encrypted_token']=seal(data.bot_token);value['ignore_env_token']=False
    if changed:value.pop('last_check',None)
    if data.enabled and not (_token(value,env_token) and data.chat_id):raise ValueError('請先設定 Bot Token 與 Chat ID 再啟用發送')
    if row:row.value=value
    else:db.add(AppSetting(key=key_for(user_id),value=value))
    drop_legacy(db,user_id)


def drop_legacy(db,user_id):
    """The pre-upgrade shared row still holds the owner's old token; it goes once they manage their own."""
    from .core.auth import system_owner
    owner=system_owner(db);legacy=db.get(AppSetting,LEGACY_KEY)
    if legacy and owner and owner.id==user_id:db.delete(legacy)


def check_token(token):
    if not re.fullmatch(r'\d{5,16}:[A-Za-z0-9_-]{20,150}',token):raise ValueError('Bot Token 格式不正確，請使用 BotFather 提供的 Token')


def call(token,method,payload=None,photo=None,timeout=None):
    if method not in {'getMe','getChat','getUpdates','sendMessage','sendPhoto','setMySettings','getManagedBotToken','setManagedBotAccessSettings','setMyCommands','answerCallbackQuery','editMessageText','getFile'}:raise ValueError('不支援的 Telegram 操作')
    if not token:raise ValueError('尚未設定 Telegram Bot Token')
    from .connectors import client
    logging.getLogger('httpx').setLevel(logging.WARNING)
    logging.getLogger('httpcore').setLevel(logging.WARNING)
    try:
        with client() as http:
            url=f"{settings().telegram_api_url.rstrip('/')}/bot{token}/{method}"
            if method=='sendPhoto':
                if not photo or len(photo)>10_000_000:raise ValueError('圖表檔案缺少或超過 Telegram 圖片上限')
                response=http.post(url,data=payload or {},files={'photo':('report.png',photo,'image/png')},follow_redirects=False)
            else:response=http.post(url,json=payload or {},follow_redirects=False,**({'timeout':timeout} if timeout else {}))
            data=response.json()
            if not data.get('ok'):
                code=data.get('error_code',response.status_code)
                messages={401:'Bot Token 無效或已撤銷，請重新從 BotFather 取得 Token',403:'Bot 無法存取這個對話，請確認沒有封鎖 Bot 並檢查群組權限',409:'這個 Bot 已有 Webhook 或其他程式正在讀取對話，請手動填入 Chat ID',429:'Telegram 暫時限制請求次數，請稍後再試'}
                message=messages.get(code,'Chat ID 無法查詢，請先對 Bot 傳送 /start，並確認填入的是對話 ID')
                raise TelegramError('Telegram：'+message,code)
            return data['result']
    except (httpx.RequestError,ValueError) as exc:
        if isinstance(exc,TelegramError):raise
        raise TelegramError('Telegram 連線未確認，請稍後檢查；錯誤內容已隱藏憑證',unsent=isinstance(exc,(httpx.ConnectError,httpx.ConnectTimeout,httpx.PoolTimeout))) from None


def download(token,file_id,limit):
    """A file somebody sent to the bot, kept in memory only."""
    path=call(token,'getFile',{'file_id':file_id}).get('file_path','')
    if not re.fullmatch(r'[\w./-]{1,300}',path) or '..' in path:raise TelegramError('Telegram：沒有拿到檔案')
    from .connectors import client
    try:
        with client() as http,http.stream('GET',f"{settings().telegram_api_url.rstrip('/')}/file/bot{token}/{path}",follow_redirects=False) as response:
            if response.status_code!=200:raise TelegramError('Telegram：沒有拿到檔案',response.status_code)
            data=b''
            for part in response.iter_bytes():
                data+=part
                if len(data)>limit:raise ValueError(f'檔案太大，請傳 {limit//1_000_000} MB 以內的檔案。')
            return data
    except httpx.RequestError:raise TelegramError('Telegram：沒有拿到檔案') from None


def split_text(text,limit=3500):
    """Telegram accepts 4096 characters per message; break at line ends."""
    parts=[]
    while text:
        if len(text)<=limit:parts.append(text);break
        pos=text.rfind('\n',0,limit)
        if pos<100:pos=limit
        parts.append(text[:pos]);text=text[pos:].lstrip('\n')
    return parts


def send_text(config,text):
    return call(config['token'],'sendMessage',{'chat_id':config['chat_id'],'text':text,'link_preview_options':{'is_disabled':True}})


def check_connection(db,user_id):
    config=configuration(db,user_id)
    bot=call(config['token'],'getMe')
    if not config['chat_id']:return {'status':'token_ok','bot_username':bot.get('username',''),'chat_id':'','chat_type':'','checked_at':now().isoformat(),'message':'Bot Token 正確，接著載入最近對話並選擇 Chat ID'}
    chat=call(config['token'],'getChat',{'chat_id':config['chat_id']})
    result={'checked_at':now().isoformat(),'bot_username':bot.get('username',''),'chat_id':str(chat['id']),'chat_type':chat.get('type',''),'status':'ok'}
    row=db.get(AppSetting,key_for(user_id))
    if row:row.value={**row.value,'last_check':result}
    else:db.add(AppSetting(key=key_for(user_id),value={'last_check':result}))
    return result


def send_test(db,user_id):
    config=configuration(db,user_id)
    if not config['enabled']:raise ValueError('Telegram 發送已關閉，請先啟用並儲存')
    message=send_text(config,'Wealth OS｜Telegram 連線測試成功。這是你手動發送的測試訊息。')
    return {'status':'sent','message_id':message['message_id']}


def chat_name(chat):return (chat.get('title') or ' '.join(x for x in (chat.get('first_name'),chat.get('last_name')) if x) or chat.get('username') or str(chat['id']))[:80]


def note_chat(db,user_id,chat):
    """While the bot is being read, 'load recent chats' cannot read it too; so remember who wrote."""
    key='tg_chats:'+user_id;row=db.get(AppSetting,key);item={'id':str(chat['id']),'type':chat.get('type',''),'name':chat_name(chat)}
    known=row.value.get('chats',[]) if row else []
    if item in known:return
    value={'chats':[item]+[c for c in known if c['id']!=item['id']][:9]}
    if row:row.value=value
    else:db.add(AppSetting(key=key,value=value))
    db.flush()


def discover_chats(db,user_id):
    config=configuration(db,user_id)
    from .telegram_listener import listening
    if 'user:'+user_id in listening(db):
        row=db.get(AppSetting,'tg_chats:'+user_id);chats=[{'id':config['chat_id'],'type':'private','name':config['chat_name'] or '目前的對話'}]+[c for c in (row.value['chats'] if row else []) if c['id']!=config['chat_id']]
        return {'chats':chats,'message':'要改用其他對話或群組：先在那裡傳一則訊息給 Bot，再按一次「載入最近對話」。'}
    updates=call(config['token'],'getUpdates',{'limit':100,'timeout':0,'allowed_updates':['message','channel_post','my_chat_member']})
    chats={}
    for update in updates:
        for kind in ['message','channel_post','my_chat_member']:
            chat=update.get(kind,{}).get('chat')
            if chat:chats[str(chat['id'])]={'id':str(chat['id']),'type':chat.get('type',''),'name':chat_name(chat)}
    return {'chats':list(chats.values()),'message':'若沒有對話，請先對 Bot 傳送 /start 再重試；已有 Webhook 的 Bot 請手動填入 Chat ID。'}
