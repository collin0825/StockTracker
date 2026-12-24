"""Household spaces: create, invite, roles, leave, archive, activity (docs/permissions-and-sharing.md §3, §7, §9).

Only from a browser session: an access token must not be able to let somebody in.
"""
import secrets
from datetime import timedelta
from typing import Literal
from fastapi import APIRouter,Depends,HTTPException,Query,Request
from pydantic import BaseModel,ConfigDict,Field,field_validator
from sqlalchemy import select,func
from ..data import json_value
from ..db import get_db,now
from . import auth as A,policy,rls,spaces
from .models import LoginEvent,Space,SpaceEvent,SpaceInvite,SpaceMember,User

router=APIRouter(prefix='/api/v1/spaces',tags=['spaces'])
Role=Literal['owner','editor','contributor','viewer']


class Strict(BaseModel):model_config=ConfigDict(extra='forbid')


class NameInput(Strict):
    name:str=Field(min_length=1,max_length=40)

    @field_validator('name')
    @classmethod
    def trimmed(cls,v):
        if not v.strip():raise ValueError('請輸入名稱')
        return v.strip()


def member_view(m):return {'user_id':m.user_id,'display_name':m.display_name,'role':m.role,'joined_at':m.joined_at,'left':m.left_at is not None}


def space_view(db,space,member):
    everyone=list(db.scalars(select(SpaceMember).where(SpaceMember.space_id==space.id).order_by(SpaceMember.joined_at,SpaceMember.user_id)))
    return {'id':space.id,'kind':space.kind,'name':space.name,'role':member.role,'can':sorted(policy.SPACE_ROLES[member.role]),'archived':space.archived_at is not None,'version':space.version,'members':[member_view(m) for m in everyone]}


def membership(db,user,sid,owner=False,archived=False,lock=False):
    """The space and the caller's own place in it; 404 for everybody else, administrators included."""
    q=select(Space).where(Space.id==sid,Space.kind=='household')
    space=db.scalar(q.with_for_update() if lock else q);member=db.get(SpaceMember,(sid,user.id)) if space else None
    if not space or not member or member.left_at or (user.spaces is not None and sid not in user.spaces) or (space.archived_at and not (archived and member.role=='owner')):raise HTTPException(404,spaces.NOT_FOUND)
    if owner and member.role!='owner':raise HTTPException(403,f'只有「{space.name}」的擁有者可以這樣做')
    rls.allow(db,sid);return space,member


@router.get('')
def mine(user=Depends(A.current_user),db=Depends(get_db)):
    """The personal space first; it is always there."""
    own={'id':user.id,'kind':'personal','name':spaces.PERSONAL_NAME,'role':'owner','can':sorted(policy.SPACE_ROLES['owner']),'archived':False,'version':1,'members':[{'user_id':user.id,'display_name':user.display_name,'role':'owner','joined_at':None,'left':False}]}
    return json_value([own]+[space_view(db,s,m) for s,m in spaces.households(db,user)])


@router.post('',status_code=201)
def create(data:NameInput,user=Depends(A.current_user),db=Depends(get_db)):
    space=spaces.create_household(db,db.get(User,user.id),data.name);db.commit()
    return json_value(space_view(db,space,db.get(SpaceMember,(space.id,user.id))))


class SpacePatch(NameInput):
    name:str|None=Field(None,min_length=1,max_length=40)
    archived:bool|None=None

    @field_validator('name')
    @classmethod
    def trimmed(cls,v):return v if v is None else NameInput.trimmed(v)


@router.patch('/{sid}')
def update(sid:str,data:SpacePatch,user=Depends(A.current_user),db=Depends(get_db)):
    space,member=membership(db,user,sid,owner=True,archived=True,lock=True)
    if data.name and data.name!=space.name:spaces.log(db,sid,user.id,'space_renamed',f'把名稱從「{space.name}」改成「{data.name}」');space.name=data.name
    if data.archived is not None and data.archived!=bool(space.archived_at):space.archived_at=now() if data.archived else None;spaces.log(db,sid,user.id,'space_archived' if data.archived else 'space_restored','封存這本帳' if data.archived else '重新開啟這本帳')
    space.version+=1;db.commit();return json_value(space_view(db,space,member))


@router.delete('/{sid}')
def remove(sid:str,confirm:str=Query(...,description='再次輸入名稱以確認'),user=Depends(A.current_user),db=Depends(get_db)):
    """Two steps on purpose: archive first (nobody can use it, an owner can reopen it), then delete for good."""
    space,_=membership(db,user,sid,owner=True,archived=True,lock=True)
    if not space.archived_at:raise ValueError('請先封存，再永久刪除')
    if confirm!=space.name:raise ValueError('確認文字與名稱不符')
    removed=spaces.purge_ledger(db,sid);db.delete(space);db.commit();return {'deleted':True,'removed':removed}


@router.get('/{sid}/events')
def events(sid:str,limit:int=Query(50,ge=1,le=200),user=Depends(A.current_user),db=Depends(get_db)):
    from ..modules.ledger.access import view
    space,member=membership(db,user,sid);hidden=view(db,spaces.SpaceContext(sid,user.id,member.role,space.name)).hidden
    q=select(SpaceEvent).where(SpaceEvent.space_id==sid).order_by(SpaceEvent.at.desc(),SpaceEvent.id).limit(limit)
    if hidden:q=q.where(~SpaceEvent.account_ids.overlap(list(hidden)))
    names=spaces.names(db,sid)
    return json_value([{'id':e.id,'at':e.at,'action':e.action,'summary':e.summary,'actor':names.get(e.actor_id,'系統')} for e in db.scalars(q)])


# ---------- members ----------

class RoleInput(Strict):role:Role


def other_member(db,sid,uid):
    row=db.get(SpaceMember,(sid,uid))
    if not row or row.left_at:raise HTTPException(404,'找不到這位成員')
    return row


@router.patch('/{sid}/members/{uid}')
def change_role(sid:str,uid:str,data:RoleInput,user=Depends(A.current_user),db=Depends(get_db)):
    membership(db,user,sid,owner=True,lock=True);row=other_member(db,sid,uid)
    if row.role=='owner' and data.role!='owner' and not spaces.other_owners(db,sid,uid):raise ValueError('至少要有一位擁有者，請先把另一位成員改成擁有者')
    if row.role!=data.role:spaces.log(db,sid,user.id,'role_changed',f'{row.display_name}：{spaces.ROLE_NAMES[row.role]} → {spaces.ROLE_NAMES[data.role]}',uid);row.role=data.role
    db.commit();return json_value(member_view(row))


@router.delete('/{sid}/members/{uid}')
def leave(sid:str,uid:str,confirm:bool=False,user=Depends(A.current_user),db=Depends(get_db)):
    """Remove someone (owners) or leave."""
    membership(db,user,sid,owner=uid!=user.id,lock=True);row=other_member(db,sid,uid)
    if row.role=='owner' and not spaces.other_owners(db,sid,uid):raise ValueError('你是唯一的擁有者，請先把另一位成員改成擁有者，或封存這本帳')
    from ..modules.ledger.split import open_balance
    rest=open_balance(db,sid,uid)
    if rest and not confirm:raise HTTPException(409,{'code':'unsettled','message':f'{"你" if uid==user.id else row.display_name}還有 NT${abs(rest):,.0f} {"沒有收回" if rest>0 else "沒有還"}。帳上會保留這個金額，確定要{"離開" if uid==user.id else "移除"}嗎？'})
    spaces.end_membership(db,row);spaces.log(db,sid,user.id,'member_left',f'{row.display_name} 離開了' if uid==user.id else f'移除 {row.display_name}',uid);db.commit()
    return {'user_id':uid,'left':True}


# ---------- invitations ----------

def invite_view(x,names):return {'id':x.id,'role':x.role,'invited_by':names.get(x.invited_by,''),'created_at':x.created_at,'expires_at':x.expires_at}


def usable():return (SpaceInvite.used_at.is_(None),SpaceInvite.revoked_at.is_(None),SpaceInvite.expires_at>now())


@router.get('/{sid}/invites')
def invites(sid:str,user=Depends(A.current_user),db=Depends(get_db)):
    membership(db,user,sid,owner=True);names=spaces.names(db,sid)
    return json_value([invite_view(x,names) for x in db.scalars(select(SpaceInvite).where(SpaceInvite.space_id==sid,*usable()).order_by(SpaceInvite.created_at.desc()))])


@router.post('/{sid}/invites',status_code=201)
def invite(sid:str,data:RoleInput,user=Depends(A.current_user),db=Depends(get_db)):
    membership(db,user,sid,owner=True,lock=True);waiting=db.scalar(select(func.count()).select_from(SpaceInvite).where(SpaceInvite.space_id==sid,*usable()))
    if len(spaces.active_members(db,sid))+waiting>=spaces.MAX_MEMBERS:raise ValueError(f'成員加上未使用的邀請最多 {spaces.MAX_MEMBERS} 位')
    raw=spaces.INVITE_PREFIX+secrets.token_urlsafe(24);row=SpaceInvite(space_id=sid,role=data.role,token_hash=A.digest(raw),invited_by=user.id,expires_at=now()+timedelta(hours=spaces.INVITE_HOURS));db.add(row)
    spaces.log(db,sid,user.id,'invited',f'產生邀請連結（{spaces.ROLE_NAMES[data.role]}）');db.commit()
    return {**json_value(invite_view(row,spaces.names(db,sid))),'token':raw}


@router.delete('/{sid}/invites/{iid}')
def revoke_invite(sid:str,iid:str,user=Depends(A.current_user),db=Depends(get_db)):
    membership(db,user,sid,owner=True);row=db.get(SpaceInvite,iid)
    if not row or row.space_id!=sid:raise HTTPException(404,'找不到這個邀請')
    row.revoked_at=row.revoked_at or now();db.commit();return {'id':iid,'revoked':True}


class InviteToken(Strict):token:str=Field(min_length=1,max_length=100)


def opened(db,request,user,raw,lock=False):
    """A usable invitation, or the same refusal for every reason. Guessing is limited like guessing passwords."""
    ip=A.client_ip(request);since=now()-timedelta(minutes=A.IP_WINDOW_MINUTES)
    tries=db.scalar(select(func.count()).select_from(LoginEvent).where(LoginEvent.event=='invite',LoginEvent.success.is_(False),LoginEvent.created_at>=since,(LoginEvent.user_id==user.id)|((LoginEvent.ip==ip) if ip else False)))
    if tries>=A.IP_MAX_FAILURES:raise HTTPException(429,f'嘗試次數過多，請 {A.IP_WINDOW_MINUTES} 分鐘後再試')
    q=select(SpaceInvite).join(Space,Space.id==SpaceInvite.space_id).where(SpaceInvite.token_hash==A.digest(raw.strip()),Space.archived_at.is_(None),*usable())
    row=db.scalar(q.with_for_update(of=SpaceInvite) if lock else q)
    if not row:
        A.record(db,'invite',False,user=db.get(User,user.id),reason='invalid',ip=ip);db.commit();raise HTTPException(404,spaces.INVITE_REFUSED)
    return row,db.get(Space,row.space_id)


@router.post('/invites/preview')
def preview(data:InviteToken,request:Request,user=Depends(A.current_user),db=Depends(get_db)):
    row,space=opened(db,request,user,data.token);place=db.get(SpaceMember,(space.id,user.id))
    return json_value({'name':space.name,'role':row.role,'invited_by':spaces.names(db,space.id).get(row.invited_by,''),'expires_at':row.expires_at,'member':bool(place and not place.left_at)})


@router.post('/invites/accept')
def accept(data:InviteToken,request:Request,user=Depends(A.current_user),db=Depends(get_db)):
    row,space=opened(db,request,user,data.token,lock=True);place=db.get(SpaceMember,(space.id,user.id))
    if place and not place.left_at:raise ValueError(f'你已經是「{space.name}」的成員')
    if len(spaces.households(db,user))>=spaces.MAX_HOUSEHOLDS:raise ValueError(f'最多同時參加 {spaces.MAX_HOUSEHOLDS} 個共用帳本')
    if place:place.left_at=None;place.joined_at=now();place.role=row.role;place.display_name=user.display_name
    else:place=SpaceMember(space_id=space.id,user_id=user.id,role=row.role,display_name=user.display_name);db.add(place)
    rls.allow(db,space.id);row.used_by=user.id;row.used_at=now();spaces.log(db,space.id,user.id,'member_joined',f'{user.display_name} 加入（{spaces.ROLE_NAMES[row.role]}）',user.id);db.commit()
    return json_value(space_view(db,space,place))
