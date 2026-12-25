"""Registering, signing in through Tailscale, one's own ways to sign in, deleting one's own account, and the
administrator's settings for all of it (core/signup.py has the rules)."""
from fastapi import APIRouter,Depends,HTTPException,Request,Response
from fastapi.responses import JSONResponse
from pydantic import Field
from sqlalchemy import select,func
from ..data import json_value
from ..db import get_db,now
from . import auth as A,net,rls,signup as S,spaces
from .auth_router import Strict,clear_cookie,set_cookie,ua
from .models import SignupLink,User,UserIdentity

router=APIRouter(prefix='/api/v1/auth',tags=['auth'])


def from_this_site(request:Request):
    """These paths work without a session, so the check for signed-in requests does not cover them."""
    if request.headers.get(A.CSRF_HEADER)!='wos':raise HTTPException(403,'缺少 X-Requested-With 標頭')


def browser(user):
    if user.via!='session':raise HTTPException(403,'請用瀏覽器登入後操作')


def welcome(request,raw,row,user,remember,status=200):
    response=JSONResponse(status_code=status,content={'user':{**json_value(A.user_view(user)),'via':'session','session_id':row.id}})
    set_cookie(response,request,raw,remember);return response


# ---------- public ----------

class Permit(Strict):
    link:str=Field('',max_length=100)      # reg_…
    invite:str=Field('',max_length=100)    # join_…


class Registration(Permit):
    username:str=Field(min_length=1,max_length=40)
    password:str=Field(min_length=1,max_length=128)
    display_name:str=Field('',max_length=80)
    remember:bool=False


@router.post('/signup/check',dependencies=[Depends(from_this_site)])
def check(data:Permit,request:Request,db=Depends(get_db)):
    how,row=S.check_link(db,data.link,data.invite,A.client_ip(request),ua(request))
    return json_value({'how':how,'expires_at':row.expires_at})


@router.post('/register',status_code=201,dependencies=[Depends(from_this_site)])
def register(data:Registration,request:Request,db=Depends(get_db)):
    ip,agent=A.client_ip(request),ua(request)
    user=S.register(db,ip,agent,data.username,data.password,data.display_name,data.link,data.invite)
    user.last_login_at=now();raw,row=A.new_session(db,user,ip,agent,data.remember)
    A.record(db,'login',True,user=user,ip=ip,user_agent=agent,detail={'method':'password','session_id':row.id,'remember':data.remember});db.commit()
    return welcome(request,raw,row,user,data.remember,201)


class TailscaleInput(Permit):remember:bool=False


@router.post('/tailscale',dependencies=[Depends(from_this_site)])
def tailscale(data:TailscaleInput,request:Request,db=Depends(get_db)):
    raw,row,user=S.tailscale_sign_in(db,request,A.client_ip(request),ua(request),data.remember,data.link,data.invite);db.commit()
    return welcome(request,raw,row,user,data.remember)


@router.get('/tailscale/enabled')
def tailscale_enabled(db=Depends(get_db)):
    """nginx asks before it passes a Tailscale header on; while this says nothing, the header is removed."""
    return Response(status_code=204,headers={'X-Tailscale-Login':'on' if S.load(db).tailscale_login else 'off'})


# ---------- own ways to sign in ----------

def identity_view(x):return {'id':x.id,'provider':x.provider,'subject':x.subject,'created_at':x.created_at,'last_used_at':x.last_used_at}


def my_ways(db,request,user):
    config=S.load(db);who=S.caller(request,config);row=S.find_identity(db,who);person=db.get(User,user.id)
    return json_value({'has_password':A.has_password(person),'items':[identity_view(x) for x in S.identities(db,user.id)],'enabled':config.tailscale_login and person.role!='admin',
                       'here':{'login':who.login,'name':who.name,'taken':bool(row)} if who else None})


@router.get('/me/identities')
def ways(request:Request,user=Depends(A.current_user),db=Depends(get_db)):return my_ways(db,request,user)


class Confirmation(Strict):password:str=Field('',max_length=128)


@router.post('/me/identities',status_code=201)
def link(data:Confirmation,request:Request,user=Depends(A.current_user),db=Depends(get_db)):
    browser(user);person=db.get(User,user.id);who=S.caller(request,S.load(db));S.confirm_person(db,request,person,data.password)
    row=S.link_identity(db,person,who);A.record(db,'identity_linked',True,user=person,ip=A.client_ip(request),user_agent=ua(request),detail={'provider':row.provider,'subject':row.subject});db.commit()
    return my_ways(db,request,user)


@router.delete('/me/identities/{iid}')
def unlink(iid:str,request:Request,user=Depends(A.current_user),db=Depends(get_db)):
    browser(user);person=db.scalar(select(User).where(User.id==user.id).with_for_update());row=S.unlink_identity(db,person,iid)
    A.record(db,'identity_removed',True,user=person,ip=A.client_ip(request),user_agent=ua(request),detail={'provider':row.provider,'subject':row.subject,'by':'self'});db.commit()
    return my_ways(db,request,user)


# ---------- deleting one's own account ----------

@router.get('/me/deletion')
def deletion(user=Depends(A.current_user),db=Depends(get_db)):
    """What would go, what stays with others, and what has to be settled first."""
    from ..modules.ledger.models import LedgerAccount,LedgerTransaction
    from ..modules.ledger.split import open_balance
    person=db.get(User,user.id);mine,alone,stuck=spaces.deletion_plan(db,person);rls.allow(db,user.id,*[s.id for s,_ in mine])
    count=lambda model:db.scalar(select(func.count()).select_from(model).where(model.space_id==user.id))
    blocked=[f'你是「{s.name}」的唯一擁有者。請先到「家庭共享」把擁有者交給另一位成員，或封存後永久刪除那本帳' for s in stuck]
    if person.role=='admin' and not A.active_admins(db,exclude=person.id):blocked.insert(0,'你是唯一的系統管理員。請先把另一個帳號設成系統管理員')
    return json_value({'blocked':blocked,'transactions':count(LedgerTransaction),'accounts':count(LedgerAccount),'households_deleted':[s.name for s in alone],
        'households_left':[{'name':s.name,'balance':open_balance(db,s.id,user.id)} for s,_ in mine if s not in alone]})


class Goodbye(Confirmation):confirm:str=Field(max_length=40)


@router.post('/me/delete')
def delete_me(data:Goodbye,request:Request,user=Depends(A.current_user),db=Depends(get_db)):
    browser(user);person=db.get(User,user.id)
    if data.confirm.strip().lower()!=person.username:raise ValueError('確認文字與帳號名稱不符')
    if person.role=='admin' and not A.active_admins(db,exclude=person.id):raise ValueError('你是唯一的系統管理員，請先把另一個帳號設成系統管理員')
    S.confirm_person(db,request,person,data.password)
    name=person.username;removed=A.delete_user(db,person,own=True)
    A.record(db,'user_deleted',True,username=name,ip=A.client_ip(request),user_agent=ua(request),detail={'by':'self','removed':removed});db.commit()
    response=JSONResponse({'deleted':True});clear_cookie(response,request);return response


# ---------- administrator ----------

def link_view(x):
    state='revoked' if x.revoked_at else 'expired' if x.expires_at<=now() else 'full' if x.uses>=x.max_uses else 'open'
    return {'id':x.id,'note':x.note,'uses':x.uses,'max_uses':x.max_uses,'created_at':x.created_at,'expires_at':x.expires_at,'state':state}


def overview(db,request):
    """The settings, and what this very request looks like: the quickest way to see whether a proxy is set up right."""
    config=S.load(db);ip,proxy=net.source(request);linked=select(UserIdentity.user_id);who=S.caller(request,config)
    named=[x.strip() for x in request.headers.get('x-forwarded-for','').split(',') if x.strip()]
    return json_value({**config.model_dump(mode='json'),'accounts':db.scalar(select(func.count()).select_from(User)),'linked':db.scalar(select(func.count()).select_from(User).where(User.id.in_(linked))),
        'only_tailscale':db.scalar(select(func.count()).select_from(User).where(User.password_hash==A.NO_PASSWORD)),
        'links':[link_view(x) for x in db.scalars(select(SignupLink).order_by(SignupLink.created_at.desc()).limit(50))],
        'connection':{'ip':ip,'proxy':proxy,'tailnet':net.in_tailnet(ip),'login':who.login if who else '','untrusted_proxy':ip if not proxy and any(x!=ip for x in named) else ''}})


@router.get('/signup')
def settings(request:Request,admin=Depends(A.require_admin),db=Depends(get_db)):return overview(db,request)


@router.put('/signup')
def save(data:S.SignupSettings,request:Request,admin=Depends(A.require_admin),db=Depends(get_db)):
    S.save(db,data);A.record(db,'signup_settings',True,user=db.get(User,admin.id),ip=A.client_ip(request),user_agent=ua(request),detail=data.model_dump(mode='json'));db.commit()
    return overview(db,request)


class LinkInput(Strict):
    note:str=Field('',max_length=80)
    max_uses:int=Field(5,ge=1,le=100)
    days:int=Field(7,ge=1,le=90)


@router.post('/signup/links',status_code=201)
def make_link(data:LinkInput,admin=Depends(A.require_admin),db=Depends(get_db)):
    raw,row=S.new_link(db,admin.id,data.note,data.max_uses,data.days);A.record(db,'signup_link_created',True,user=db.get(User,admin.id),detail={'link_id':row.id,'note':row.note,'max_uses':row.max_uses,'days':data.days});db.commit()
    return {**json_value(link_view(row)),'token':raw}


@router.delete('/signup/links/{lid}')
def revoke_link(lid:str,admin=Depends(A.require_admin),db=Depends(get_db)):
    row=db.get(SignupLink,lid)
    if not row:raise HTTPException(404,'找不到這個註冊連結')
    if not row.revoked_at:row.revoked_at=now();A.record(db,'signup_link_revoked',True,user=db.get(User,admin.id),detail={'link_id':row.id,'note':row.note})
    db.commit();return json_value(link_view(row))
