"""Each person's own Telegram bot; the setup bot, the alert bot and the alert status for administrators."""
from fastapi import APIRouter,Depends
from .core import alerts
from .core.auth import current_user,require_admin
from .db import get_db
from .schemas import AlertConnectInput,AlertLevelInput,BotTokenInput,TelegramInput
from . import telegram_setup as setup
from .telegram_listener import listening
from .telegram import public_configuration,update_configuration,check_connection,send_test,discover_chats

router=APIRouter(prefix='/api/v1',tags=['telegram'])


def _mine(db,user):
    heard=listening(db);error=heard.get('user:'+user.id)
    return {**public_configuration(db,user.id),'receiving':error=='','receiving_error':error or '','connect':setup.state(db,user.id,'personal'),'easy_setup':bool(setup.read(db,setup.MANAGER)),
            # Connected to the alert bot: the choice on the own bot no longer applies.
            'alerts_by_alert_bot':user.is_admin and user.id in setup.read(db,setup.ALERTS).get('people',{})}


@router.get('/me/telegram')
def mine(user=Depends(current_user),db=Depends(get_db)):return _mine(db,user)


@router.put('/me/telegram')
def save(data:TelegramInput,user=Depends(current_user),db=Depends(get_db)):
    update_configuration(db,user.id,data);db.commit()
    return _mine(db,user)


@router.post('/me/telegram/connect')
def connect(user=Depends(current_user),db=Depends(get_db)):
    result=setup.begin(db,user,'personal');db.commit();return result


@router.delete('/me/telegram/connect')
def stop_connecting(user=Depends(current_user),db=Depends(get_db)):
    setup.cancel(db,user.id,'personal');db.commit();return {'stage':'none'}


@router.post('/me/telegram/check')
def check(user=Depends(current_user),db=Depends(get_db)):
    result=check_connection(db,user.id);db.commit();return result


@router.post('/me/telegram/test')
def test(user=Depends(current_user),db=Depends(get_db)):return send_test(db,user.id)


@router.post('/me/telegram/chats')
def chats(user=Depends(current_user),db=Depends(get_db)):return discover_chats(db,user.id)


@router.get('/system/alerts')
def alert_status(admin=Depends(require_admin),db=Depends(get_db)):return alerts.status(db)


@router.post('/system/alerts/test')
def alert_test(admin=Depends(require_admin),db=Depends(get_db)):return alerts.send_test(db,admin.id)


def _bots(db,admin):
    """Both shared bots without their tokens."""
    from .core.models import User
    manager,alert,heard=setup.read(db,setup.MANAGER),setup.read(db,setup.ALERTS),listening(db);people=alert.get('people',{})
    admins=db.query(User).filter(User.role=='admin',User.active.is_(True)).order_by(User.created_at).all()
    def bot(kind,value):return {'configured':bool(value),'username':value.get('username',''),'listening':kind in heard and not heard[kind],'error':heard.get(kind,'')}
    return {'manager':bot('manager',manager),
            'alerts':{**bot('alerts',alert),'me':{'connected':admin.id in people,'level':people.get(admin.id,{}).get('level','warning'),'runs':people.get(admin.id,{}).get('runs','all'),'chat_name':people.get(admin.id,{}).get('name','')},
                      'people':[{'name':u.display_name or u.username,'connected':u.id in people} for u in admins],
                      'connect':{p:setup.state(db,admin.id,p) for p in ('alerts','join')}}}


@router.get('/system/telegram')
def bots(admin=Depends(require_admin),db=Depends(get_db)):return _bots(db,admin)


@router.put('/system/telegram/manager')
def set_manager(data:BotTokenInput,admin=Depends(require_admin),db=Depends(get_db)):
    setup.save_manager(db,data.bot_token);db.commit();return _bots(db,admin)


@router.delete('/system/telegram/manager')
def drop_manager(admin=Depends(require_admin),db=Depends(get_db)):
    """Bots that already exist keep working; only new ones cannot be made."""
    setup.remove(db,setup.MANAGER);db.commit();return _bots(db,admin)


@router.post('/system/telegram/connect')
def connect_alerts(data:AlertConnectInput,admin=Depends(require_admin),db=Depends(get_db)):
    result=setup.begin(db,admin,data.purpose);db.commit();return result


@router.delete('/system/telegram/connect')
def stop_connecting_alerts(admin=Depends(require_admin),db=Depends(get_db)):
    for purpose in ('alerts','join'):setup.cancel(db,admin.id,purpose)
    db.commit();return _bots(db,admin)


@router.put('/system/telegram/alerts')
def set_alert_bot(data:BotTokenInput,admin=Depends(require_admin),db=Depends(get_db)):
    setup.save_alert_bot(db,data.bot_token);db.commit();return _bots(db,admin)


@router.delete('/system/telegram/alerts')
def drop_alert_bot(admin=Depends(require_admin),db=Depends(get_db)):
    """Alerts go to the administrators' own bots again, for those who chose that."""
    setup.remove(db,setup.ALERTS);db.commit();return _bots(db,admin)


@router.put('/system/telegram/alerts/me')
def alert_level(data:AlertLevelInput,admin=Depends(require_admin),db=Depends(get_db)):
    value=setup.read(db,setup.ALERTS,lock=True)
    if admin.id not in value.get('people',{}):raise ValueError('請先連接告警 bot')
    value['people']={**value['people'],admin.id:{**value['people'][admin.id],**data.model_dump(exclude_none=True)}};setup.write(db,setup.ALERTS,value);db.commit();return _bots(db,admin)


@router.delete('/system/telegram/alerts/me')
def leave_alerts(admin=Depends(require_admin),db=Depends(get_db)):
    value=setup.read(db,setup.ALERTS,lock=True)
    if value:value['people']={k:v for k,v in value.get('people',{}).items() if k!=admin.id};setup.write(db,setup.ALERTS,value);db.commit()
    return _bots(db,admin)
