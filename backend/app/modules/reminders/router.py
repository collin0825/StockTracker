"""Reminders on the website. Always the caller's own; there are none for a shared ledger."""
from datetime import date,timedelta
from decimal import Decimal
from typing import Literal
from fastapi import APIRouter,Depends,HTTPException
from pydantic import BaseModel,ConfigDict,Field,field_validator
from ...core import rls
from ...core.auth import current_user
from ...db import get_db,now
from ...telegram import configuration,ready
from ..wealth import fx
from . import bot,service
from .words import MAX_DAYS,on_day

router=APIRouter(prefix='/api/v1/reminders',tags=['reminders'])


class Strict(BaseModel):model_config=ConfigDict(extra='forbid')


class ReminderInput(Strict):
    name:str=Field(min_length=1,max_length=100)
    account_id:str|None=Field(None,max_length=36)
    amount:Decimal|None=Field(None,ge=0,le=100000000,decimal_places=2)
    currency:str=Field('TWD',pattern=r'^[A-Z]{3}$')
    due_on:date
    anchor_day:int|None=Field(None,ge=1,le=31)   # 31 with a due date at the end of a month: always the last day
    repeat:Literal['none','weekly','monthly','bimonthly','yearly']='none'
    remind_at:str=Field('09:00',pattern=r'^([01]\d|2[0-3]):[0-5]\d$')
    days_before:list[int]=Field(default_factory=lambda:[3,0],min_length=1,max_length=8)

    @field_validator('currency')
    @classmethod
    def known_currency(cls,v):return fx.check(v)

    @field_validator('name')
    @classmethod
    def not_blank(cls,v):
        if not v.strip():raise ValueError('請填名稱')
        return v.strip()

    @field_validator('days_before')
    @classmethod
    def near(cls,v):
        if any(not 0<=d<=MAX_DAYS for d in v):raise ValueError(f'提前的天數須在 0–{MAX_DAYS} 之間')
        return sorted(set(v),reverse=True)


def mine(user=Depends(current_user),db=Depends(get_db)):rls.allow(db,user.id);return user


def found(db,user,rid):
    r=service.own(db,user.id,rid)
    if not r or r.status=='draft':raise HTTPException(404,'找不到這個提醒')
    return r


def shown(db,r,stamp):
    db.commit();return next(x for x in service.view(db,r.user_id,stamp) if x['id']==r.id)


def anchor(data):
    if data.anchor_day and on_day(data.due_on.year,data.due_on.month,data.anchor_day)!=data.due_on:raise ValueError('每月的日期和到期日不一致')
    return data.anchor_day or data.due_on.day


@router.get('')
def reminders(user=Depends(mine),db=Depends(get_db)):
    config=configuration(db,user.id);connected=bool(config['token'] and config['chat_id'])
    return {'items':service.view(db,user.id,now()),'telegram':'ready' if ready(config,'reminders') else 'off' if connected else 'none'}


@router.post('',status_code=201)
def create(data:ReminderInput,user=Depends(mine),db=Depends(get_db)):
    stamp=now();service.check_account(db,user.id,data.account_id);day=service.today(stamp)
    if data.due_on<day:raise ValueError('到期日已經過了')
    if data.due_on>day+timedelta(days=1830):raise ValueError('到期日太遠了，請選五年以內的日期')
    r=service.make(db,user.id,stamp,name=data.name,due=data.due_on,anchor=anchor(data),kind='card' if data.account_id else 'other',account_id=data.account_id,amount=data.amount,currency=data.currency,repeat=data.repeat,remind_at=data.remind_at,days=data.days_before)
    service.settle(db,r,stamp);return shown(db,r,stamp)


@router.put('/{rid}')
def change(rid:str,data:ReminderInput,user=Depends(mine),db=Depends(get_db)):
    r=found(db,user,rid);stamp=now();day=anchor(data)
    if data.account_id!=r.account_id:
        service.check_account(db,user.id,data.account_id)
        if r.follows_card:raise ValueError('這是信用卡帳戶的繳款提醒，不能改成別張卡。請到「記帳設定」關閉後另外新增')
    if data.due_on!=r.due_on and data.due_on<service.today(stamp):raise ValueError('到期日已經過了')
    if r.follows_card and data.repeat!='monthly':raise ValueError('這是信用卡帳戶每月的繳款提醒，不能改成其他頻率')
    if data.due_on!=r.due_on or data.repeat!=r.repeat or data.repeat!='none' and day!=r.anchor_day:service.set_due(r,data.due_on,day)
    if r.status=='done':r.status='active'
    r.name=data.name;r.account_id=data.account_id;r.kind='card' if data.account_id else r.kind if not r.account_id and r.source!='web' else 'other';r.amount=data.amount;r.currency=data.currency;r.repeat=data.repeat;r.remind_at=data.remind_at;r.days_before=data.days_before
    bot.moved(db,r);service.touch(db,r,stamp);service.settle(db,r,stamp);return shown(db,r,stamp)


class PaidInput(Strict):
    due_on:date                                               # the period the page showed
    account_id:str|None=Field(None,max_length=36)             # paid from: also record a transfer to the card
    amount:Decimal|None=Field(None,gt=0,le=100000000,decimal_places=2)   # when the bill was not known before


@router.post('/{rid}/paid')
def paid(rid:str,data:PaidInput,user=Depends(mine),db=Depends(get_db)):
    r=found(db,user,rid);stamp=now()
    if data.amount and r.due_on==data.due_on:r.amount=data.amount
    event,_=service.pay(db,r,data.due_on,stamp,'web')
    if not event:raise HTTPException(409,'這一期已經結束了，請重新整理')
    if data.account_id and not (event.transaction_id or event.detail.get('transactions')):service.record_payment(db,r,data.due_on,data.account_id,stamp)
    return shown(db,r,stamp)


class PeriodInput(Strict):due_on:date


@router.post('/{rid}/undo')
def undo(rid:str,data:PeriodInput,user=Depends(mine),db=Depends(get_db)):
    r=found(db,user,rid);stamp=now()
    if not service.unpay(db,r,data.due_on,stamp):raise HTTPException(409,'這一期沒有標記過，請重新整理')
    r.detail={**r.detail,'by_hand':True};return shown(db,r,stamp)


class StatusInput(Strict):status:Literal['active','paused']


@router.post('/{rid}/status')
def status(rid:str,data:StatusInput,user=Depends(mine),db=Depends(get_db)):
    r=found(db,user,rid);stamp=now()
    if data.status=='paused':r.status='paused';service.touch(db,r,stamp)
    elif r.status!='active':service.resume(db,r,stamp)
    return shown(db,r,stamp)


@router.delete('/{rid}')
def delete(rid:str,user=Depends(mine),db=Depends(get_db)):
    db.delete(found(db,user,rid));db.commit();return {'id':rid,'deleted':True}
