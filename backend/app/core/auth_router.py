"""Login, own account (password, sessions, tokens, history) and admin user management."""
from decimal import Decimal
from typing import Literal
from fastapi import APIRouter,Depends,HTTPException,Request,Response,Query
from fastapi.responses import JSONResponse
from pydantic import BaseModel,ConfigDict,Field
from sqlalchemy import select,func
from ..config import settings
from ..db import get_db,now
from ..data import json_value
from . import auth as A,policy,quota,signup
from .models import User,UserIdentity,UserSession,ApiToken,LoginEvent,Space,SpaceMember

Role=Literal['admin','member','viewer']

router=APIRouter(prefix='/api/v1/auth',tags=['auth'])


class Strict(BaseModel):model_config=ConfigDict(extra='forbid')


def secure_cookie(request):
    mode=settings().cookie_secure.lower()
    if mode in ('true','1','yes'):return True
    if mode in ('false','0','no'):return False
    return (request.headers.get('x-forwarded-proto') or request.url.scheme)=='https'


def set_cookie(response,request,raw,remember):
    response.set_cookie(A.COOKIE,raw,max_age=settings().session_remember_days*86400 if remember else None,httponly=True,samesite='strict',secure=secure_cookie(request),path='/')


def clear_cookie(response,request):
    response.delete_cookie(A.COOKIE,path='/',httponly=True,samesite='strict',secure=secure_cookie(request))


def ua(request):return request.headers.get('user-agent','')[:300]


def me_view(db,principal):
    user=db.get(User,principal.id)
    return {**json_value(A.user_view(user)),'via':principal.via,'session_id':principal.session_id,'scopes':[s for s in policy.SCOPES if principal.has(s)]}


# ---------- public ----------

@router.get('/status')
def status(request:Request,db=Depends(get_db)):
    """Lets the login page decide what to show; never requires a session."""
    users=db.scalar(select(func.count()).select_from(User))
    principal=A.resolve(request)
    config=signup.load(db);body={'authenticated':bool(principal and principal.id),'setup_required':not users,'user':None,'signup':config.mode,'tailscale':None}
    if principal and principal.id:body['user']=me_view(db,principal)
    else:body['tailscale']=signup.greeting(db,config,request)
    return body


class LoginInput(Strict):
    username:str=Field(min_length=1,max_length=40)
    password:str=Field(min_length=1,max_length=128)
    remember:bool=False


@router.post('/login')
def login(data:LoginInput,request:Request,db=Depends(get_db)):
    try:raw,row,user=A.login(db,data.username,data.password,A.client_ip(request),ua(request),data.remember)
    except A.LoginFailed as exc:return JSONResponse(status_code=exc.status,content={'detail':exc.message})
    db.commit()
    response=JSONResponse({'user':{**json_value(A.user_view(user)),'via':'session','session_id':row.id}})
    set_cookie(response,request,raw,data.remember)
    return response


# ---------- own account ----------

@router.post('/logout')
def logout(request:Request,user=Depends(A.current_user),db=Depends(get_db)):
    if user.session_id:
        row=db.get(UserSession,user.session_id)
        if row and not row.revoked_at:row.revoked_at=now()
    A.record(db,'logout',True,user=db.get(User,user.id),ip=A.client_ip(request),user_agent=ua(request));db.commit()
    response=JSONResponse({'logged_out':True});clear_cookie(response,request)
    return response


@router.get('/me')
def me(user=Depends(A.current_user),db=Depends(get_db)):return me_view(db,user)


class ProfileInput(Strict):display_name:str=Field(min_length=1,max_length=80)


@router.patch('/me')
def profile(data:ProfileInput,user=Depends(A.current_user),db=Depends(get_db)):
    row=db.get(User,user.id);row.display_name=data.display_name.strip();row.updated_at=now();db.commit()
    return me_view(db,user)


class PasswordChange(Strict):
    current_password:str=Field('',max_length=128)   # empty: the account has none yet, and Tailscale says who it is
    new_password:str=Field(min_length=1,max_length=128)


@router.post('/me/password')
def change_password(data:PasswordChange,request:Request,user=Depends(A.current_user),db=Depends(get_db)):
    if user.via!='session':raise HTTPException(403,'請用瀏覽器登入後變更密碼')
    row=db.get(User,user.id)
    signup.confirm_person(db,request,row,data.current_password)
    A.set_password(db,row,data.new_password)
    revoked=A.revoke_sessions(db,row.id,keep=user.session_id)
    A.record(db,'password_change',True,user=row,ip=A.client_ip(request),user_agent=ua(request),detail={'other_sessions_revoked':revoked});db.commit()
    return {'changed':True,'other_sessions_revoked':revoked}


def session_view(row,current):
    return {'id':row.id,'current':row.id==current,'remember':row.remember,'ip':row.ip,'user_agent':row.user_agent,'created_at':row.created_at,'last_seen_at':row.last_seen_at,'expires_at':row.expires_at}


@router.get('/me/sessions')
def sessions(user=Depends(A.current_user),db=Depends(get_db)):
    rows=db.scalars(select(UserSession).where(UserSession.user_id==user.id,UserSession.revoked_at.is_(None),UserSession.expires_at>now()).order_by(UserSession.last_seen_at.desc()))
    return json_value([session_view(x,user.session_id) for x in rows])


@router.delete('/me/sessions/{sid}')
def session_revoke(sid:str,user=Depends(A.current_user),db=Depends(get_db)):
    row=db.get(UserSession,sid)
    if not row or row.user_id!=user.id:raise HTTPException(404,'找不到登入裝置')
    row.revoked_at=row.revoked_at or now();db.commit()
    return {'id':sid,'revoked':True,'current':sid==user.session_id}


@router.post('/me/sessions/revoke-others')
def sessions_revoke_others(user=Depends(A.current_user),db=Depends(get_db)):
    count=A.revoke_sessions(db,user.id,keep=user.session_id);db.commit()
    return {'revoked':count}


@router.get('/me/events')
def my_events(limit:int=Query(50,ge=1,le=200),user=Depends(A.current_user),db=Depends(get_db)):
    rows=db.scalars(select(LoginEvent).where(LoginEvent.user_id==user.id).order_by(LoginEvent.created_at.desc()).limit(limit))
    return json_value([event_view(x) for x in rows])


def event_view(x):return {'id':x.id,'username':x.username,'event':x.event,'success':x.success,'reason':x.reason,'method':(x.detail or {}).get('method',''),'how':(x.detail or {}).get('how',''),'ip':x.ip,'user_agent':x.user_agent,'created_at':x.created_at}


def token_view(x):return {'id':x.id,'name':x.name,'prefix':x.prefix,'scopes':x.scopes,'space_ids':x.space_ids,'created_at':x.created_at,'last_used_at':x.last_used_at,'expires_at':x.expires_at,'revoked':x.revoked_at is not None}


@router.get('/me/tokens')
def tokens(user=Depends(A.current_user),db=Depends(get_db)):
    return json_value([token_view(x) for x in db.scalars(select(ApiToken).where(ApiToken.user_id==user.id).order_by(ApiToken.created_at.desc()))])


class TokenInput(Strict):
    name:str=Field(min_length=1,max_length=100)
    expires_days:int|None=Field(None,ge=1,le=730)
    # Read-only unless the caller asks for more.
    scopes:list[str]|None=Field(None,max_length=20)
    space_ids:list[str]=Field(default_factory=list,max_length=20)   # households, besides the personal ledger


@router.post('/me/tokens',status_code=201)
def token_create(data:TokenInput,user=Depends(A.current_user),db=Depends(get_db)):
    if user.via!='session':raise HTTPException(403,'請用瀏覽器登入後建立存取權杖')
    raw,row=A.new_api_token(db,db.get(User,user.id),data.name,data.expires_days,[s for s in policy.READ_ONLY if user.has(s)] if data.scopes is None else data.scopes,data.space_ids)
    A.record(db,'token_created',True,user=db.get(User,user.id),detail={'token_id':row.id,'name':row.name,'scopes':row.scopes,'spaces':len(row.space_ids)});db.commit()
    return {**json_value(token_view(row)),'token':raw,'notice':'權杖只顯示這一次；可用於 MCP（Authorization: Bearer）與腳本，只能做勾選的事。'}


@router.get('/me/tokens/scopes')
def token_scopes(user=Depends(A.current_user)):
    return [{'id':k,'description':v,'read_only':k in policy.READ_ONLY} for k,v in policy.SCOPES.items() if user.has(k)]


@router.delete('/me/tokens/{tid}')
def token_revoke(tid:str,user=Depends(A.current_user),db=Depends(get_db)):
    row=db.get(ApiToken,tid)
    if not row or row.user_id!=user.id:raise HTTPException(404,'找不到權杖')
    row.revoked_at=row.revoked_at or now();db.commit()
    return {'id':tid,'revoked':True}


# ---------- admin: users ----------

@router.get('/users')
def users(admin=Depends(A.require_admin),db=Depends(get_db)):
    active=dict(db.execute(select(UserSession.user_id,func.count()).where(UserSession.revoked_at.is_(None),UserSession.expires_at>now()).group_by(UserSession.user_id)).all())
    # How many households, never which ones: that is not an administrator's business.
    shared=dict(db.execute(select(SpaceMember.user_id,func.count()).join(Space,Space.id==SpaceMember.space_id).where(Space.kind=='household',Space.archived_at.is_(None),SpaceMember.left_at.is_(None)).group_by(SpaceMember.user_id)).all())
    linked=set(db.scalars(select(UserIdentity.user_id)))
    return json_value([{**A.user_view(x),'tailscale':x.id in linked,'active_sessions':active.get(x.id,0),'households':shared.get(x.id,0),'ai_quota':quota.status(db,x)} for x in db.scalars(select(User).order_by(User.created_at))])


class UserCreate(Strict):
    username:str=Field(min_length=3,max_length=40)
    display_name:str=Field('',max_length=80)
    role:Role='member'
    disabled_scopes:list[str]=Field(default_factory=list,max_length=20)
    password:str=Field(min_length=1,max_length=128)


@router.post('/users',status_code=201)
def user_create(data:UserCreate,admin=Depends(A.require_admin),db=Depends(get_db)):
    user=A.create_user(db,data.username,data.password,data.role,data.display_name,must_change=True,actor=admin,disabled_scopes=data.disabled_scopes);db.commit()
    return json_value(A.user_view(user))


class UserPatch(Strict):
    display_name:str|None=Field(None,min_length=1,max_length=80)
    role:Role|None=None
    disabled_scopes:list[str]|None=Field(None,max_length=20)
    active:bool|None=None
    unlock:bool=False
    # Sending null clears a personal limit and returns to the site default.
    ai_daily_calls:int|None=Field(None,ge=0,le=10000)
    ai_monthly_usd:Decimal|None=Field(None,ge=0,le=10000)


def target(db,uid):
    row=db.get(User,uid)
    if not row:raise HTTPException(404,'找不到使用者')
    return row


@router.patch('/users/{uid}')
def user_patch(uid:str,data:UserPatch,admin=Depends(A.require_admin),db=Depends(get_db)):
    row=target(db,uid)
    demoted=data.role not in (None,'admin')
    losing_admin=(demoted and row.role=='admin') or (data.active is False and row.role=='admin' and row.active)
    if losing_admin and not A.active_admins(db,exclude=row.id):raise ValueError('至少要保留一位啟用中的管理員')
    if uid==admin.id and (data.active is False or demoted):raise ValueError('不能停用或降級自己的帳號')
    if data.role=='admin' and row.role!='admin':
        if not A.has_password(row):raise ValueError('這個帳號沒有密碼，只用 Tailscale 登入。系統管理員必須用密碼登入，請先替對方重設密碼')
        if signup.drop_identities(db,row):   # whoever is signed in that way must not become an administrator
            A.revoke_sessions(db,row.id);A.record(db,'identity_removed',True,user=row,detail={'by':admin.username,'why':'admin'})
    if data.display_name is not None:row.display_name=data.display_name.strip()
    if data.role:row.role=data.role
    if data.disabled_scopes is not None:row.disabled_scopes=policy.switched_off(data.disabled_scopes)
    if data.active is not None:
        row.active=data.active
        if not data.active:A.revoke_sessions(db,row.id)
    for key in ('ai_daily_calls','ai_monthly_usd'):
        if key in data.model_fields_set:setattr(row,key,getattr(data,key))
    if data.unlock:row.locked_until=None;row.failed_attempts=0
    row.updated_at=now()
    A.record(db,'user_updated',True,user=row,detail={'by':admin.username,**data.model_dump(mode='json',exclude_unset=True)});db.commit()
    return json_value(A.user_view(row))


class PasswordReset(Strict):password:str=Field(min_length=1,max_length=128)


@router.post('/users/{uid}/password')
def user_password(uid:str,data:PasswordReset,admin=Depends(A.require_admin),db=Depends(get_db)):
    row=target(db,uid)
    if uid==admin.id:raise ValueError('請到「我的帳號」變更自己的密碼')
    A.set_password(db,row,data.password,must_change=True)
    revoked=A.revoke_sessions(db,row.id)
    A.record(db,'password_reset',True,user=row,detail={'by':admin.username,'sessions_revoked':revoked});db.commit()
    return {'reset':True,'must_change_password':True,'sessions_revoked':revoked}


@router.delete('/users/{uid}')
def user_delete(uid:str,confirm:str=Query(...,description='再次輸入帳號名稱以確認'),admin=Depends(A.require_admin),db=Depends(get_db)):
    row=target(db,uid)
    if uid==admin.id:raise ValueError('不能刪除自己的帳號')
    if confirm!=row.username:raise ValueError('確認文字與帳號名稱不符')
    if row.role=='admin' and row.active and not A.active_admins(db,exclude=row.id):raise ValueError('至少要保留一位啟用中的管理員')
    name=row.username;removed=A.delete_user(db,row)
    A.record(db,'user_deleted',True,username=name,detail={'by':admin.username,'removed':removed});db.commit()
    return {'deleted':True,'removed':removed}


@router.get('/events')
def events(limit:int=Query(100,ge=1,le=500),failed_only:bool=False,admin=Depends(A.require_admin),db=Depends(get_db)):
    q=select(LoginEvent).order_by(LoginEvent.created_at.desc()).limit(limit)
    if failed_only:q=q.where(LoginEvent.success.is_(False))
    return json_value([event_view(x) for x in db.scalars(q)])
