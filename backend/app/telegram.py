"""Telegram configuration and native Bot API calls; no secrets in responses or logs."""
import logging
import re
import httpx
from .config import settings
from .credentials import seal,unseal
from .models import AppSetting
from .db import now


def configuration(db):
    row=db.get(AppSetting,'telegram')
    value=row.value if row else {}
    token=unseal(value['encrypted_token']) if value.get('encrypted_token') else '' if value.get('ignore_env_token') else settings().telegram_bot_token
    return {'enabled':value.get('enabled',settings().telegram_enabled),'include_charts':value.get('include_charts',True),'token':token,'chat_id':value.get('chat_id',settings().telegram_chat_id),'last_check':value.get('last_check')}


def public_configuration(db):
    config=configuration(db)
    return {k:v for k,v in config.items() if k!='token'} | {'token_configured':bool(config['token']),'configured':bool(config['token'] and config['chat_id']),'encryption_ready':bool(settings().credential_encryption_key)}


def update_configuration(db,data):
    row=db.get(AppSetting,'telegram')
    value=dict(row.value) if row else {}
    changed=(data.chat_id!=value.get('chat_id',settings().telegram_chat_id)) or bool(data.bot_token) or data.clear_token
    value.update(enabled=data.enabled,chat_id=data.chat_id,include_charts=data.include_charts)
    if data.clear_token:value.pop('encrypted_token',None);value['ignore_env_token']=True
    if data.bot_token:
        if not re.fullmatch(r'\d{5,16}:[A-Za-z0-9_-]{20,150}',data.bot_token):raise ValueError('Bot Token 格式不正確，請使用 BotFather 提供的 Token')
        value['encrypted_token']=seal(data.bot_token);value['ignore_env_token']=False
    if changed:value.pop('last_check',None)
    token=unseal(value['encrypted_token']) if value.get('encrypted_token') else '' if value.get('ignore_env_token') else settings().telegram_bot_token
    if data.enabled and not (token and data.chat_id):raise ValueError('請先設定 Bot Token 與 Chat ID 再啟用發送')
    if row:row.value=value
    else:db.add(AppSetting(key='telegram',value=value))


def call(token,method,payload=None,photo=None):
    if method not in {'getMe','getChat','getUpdates','sendMessage','sendPhoto'}:raise ValueError('不支援的 Telegram 操作')
    if not token:raise ValueError('尚未設定 Telegram Bot Token')
    from .connectors import client
    logging.getLogger('httpx').setLevel(logging.WARNING)
    logging.getLogger('httpcore').setLevel(logging.WARNING)
    try:
        with client() as http:
            url=f'https://api.telegram.org/bot{token}/{method}'
            if method=='sendPhoto':
                if not photo or len(photo)>10_000_000:raise ValueError('圖表檔案缺少或超過 Telegram 圖片上限')
                response=http.post(url,data=payload or {},files={'photo':('report.png',photo,'image/png')},follow_redirects=False)
            else:response=http.post(url,json=payload or {},follow_redirects=False)
            data=response.json()
            if not data.get('ok'):
                code=data.get('error_code',response.status_code)
                messages={401:'Bot Token 無效或已撤銷，請重新從 BotFather 取得 Token',403:'Bot 無法存取這個對話，請確認沒有封鎖 Bot 並檢查群組權限',409:'這個 Bot 已有 Webhook 或其他程式正在讀取對話，請手動填入 Chat ID',429:'Telegram 暫時限制請求次數，請稍後再試'}
                message=messages.get(code,'Chat ID 無法查詢，請先對 Bot 傳送 /start，並確認填入的是對話 ID')
                raise ValueError('Telegram：'+message)
            return data['result']
    except (httpx.RequestError,ValueError) as exc:
        if isinstance(exc,ValueError) and str(exc).startswith('Telegram：'):raise
        raise ValueError('Telegram 連線未確認，請稍後檢查；錯誤內容已隱藏憑證') from None


def check_connection(db):
    config=configuration(db)
    bot=call(config['token'],'getMe')
    if not config['chat_id']:return {'status':'token_ok','bot_username':bot.get('username',''),'chat_id':'','chat_type':'','checked_at':now().isoformat(),'message':'Bot Token 正確，接著載入最近對話並選擇 Chat ID'}
    chat=call(config['token'],'getChat',{'chat_id':config['chat_id']})
    result={'checked_at':now().isoformat(),'bot_username':bot.get('username',''),'chat_id':str(chat['id']),'chat_type':chat.get('type',''),'status':'ok'}
    row=db.get(AppSetting,'telegram')
    if row:row.value={**row.value,'last_check':result}
    else:db.add(AppSetting(key='telegram',value={'last_check':result}))
    return result


def send_test(db):
    config=configuration(db)
    if not config['enabled']:raise ValueError('Telegram 發送已關閉，請先啟用並儲存')
    message=call(config['token'],'sendMessage',{'chat_id':config['chat_id'],'text':'台股研究室｜Telegram 連線測試成功。此為你手動發送的測試訊息。','link_preview_options':{'is_disabled':True}})
    return {'status':'sent','message_id':message['message_id']}


def discover_chats(db):
    config=configuration(db)
    updates=call(config['token'],'getUpdates',{'limit':100,'timeout':0,'allowed_updates':['message','channel_post','my_chat_member']})
    chats={}
    for update in updates:
        for kind in ['message','channel_post','my_chat_member']:
            chat=update.get(kind,{}).get('chat')
            if chat:chats[str(chat['id'])]={'id':str(chat['id']),'type':chat.get('type',''),'name':chat.get('title') or chat.get('first_name') or chat.get('username') or str(chat['id'])}
    return {'chats':list(chats.values()),'message':'若沒有對話，請先對 Bot 傳送 /start 再重試；已有 Webhook 的 Bot 請手動填入 Chat ID。'}
