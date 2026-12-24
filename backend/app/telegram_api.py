"""Each person's own Telegram bot, and the system-alert status for administrators."""
from fastapi import APIRouter,Depends
from .core import alerts
from .core.auth import current_user,require_admin
from .db import get_db
from .schemas import TelegramInput
from .telegram import public_configuration,update_configuration,check_connection,send_test,discover_chats

router=APIRouter(prefix='/api/v1',tags=['telegram'])


@router.get('/me/telegram')
def mine(user=Depends(current_user),db=Depends(get_db)):return public_configuration(db,user.id)


@router.put('/me/telegram')
def save(data:TelegramInput,user=Depends(current_user),db=Depends(get_db)):
    update_configuration(db,user.id,data);db.commit()
    return public_configuration(db,user.id)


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
