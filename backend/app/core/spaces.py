"""Spaces: the border of one ledger (docs/permissions-and-sharing.md).

Accounts, categories, transactions, budgets, holdings and merchant memory belong to exactly one
space. Everybody has a personal space whose id is their user id and which nobody else can ever
enter; it needs no lookup, so a missing row cannot lock anyone out of their own ledger. A household
space has members, each with a role.

A request names a space with `?space=<id>`; without it, it means the person's own. Handlers take
`space=Depends(current_space)`: by then membership and the capability the route needs
(core/policy.py) are checked. Membership is read on every request and never cached.
"""
from dataclasses import dataclass
from fastapi import Depends,HTTPException,Query,Request
from sqlalchemy import select
from ..db import get_db
from . import policy
from .auth import current_user
from .models import Space,SpaceMember,User

PERSONAL_NAME='個人'
NOT_FOUND='找不到這個空間'  # also for people who are not members: they must not learn that it exists


@dataclass(frozen=True)
class SpaceContext:
    """A space the caller may use. `space_id` selects rows, `user_id` is the person acting."""
    space_id:str
    user_id:str
    role:str
    name:str=PERSONAL_NAME

    @property
    def personal(self):return self.space_id==self.user_id

    def can(self,capability):return capability in policy.SPACE_ROLES[self.role]


def personal(user_id):return SpaceContext(user_id,user_id,'owner')


def resolve(db,principal,space_id=None):
    """The caller's place in a space, or None when there is none to know about."""
    if not space_id or space_id==principal.id:return personal(principal.id)
    if principal.spaces is not None and space_id not in principal.spaces:return None
    found=db.execute(select(SpaceMember.role,Space.name).join(Space,Space.id==SpaceMember.space_id).where(
        SpaceMember.space_id==space_id,SpaceMember.user_id==principal.id,SpaceMember.left_at.is_(None),Space.archived_at.is_(None),Space.kind=='household')).first()
    return SpaceContext(space_id,principal.id,found.role,found.name) if found and found.role in policy.SPACE_ROLES else None


def current_space(request:Request,space:str|None=Query(None,max_length=36,description='空間 id；省略＝個人空間'),principal=Depends(current_user),db=Depends(get_db)):
    context=resolve(db,principal,space)
    if not context:raise HTTPException(404,NOT_FOUND)
    needs=policy.capability(request.method,request.scope['path'])
    if needs is None or not context.can(needs):raise HTTPException(403,f'你在「{context.name}」的角色不能做這件事')
    return context


def create_personal(db,user):
    db.add(Space(id=user.id,kind='personal',name=PERSONAL_NAME,created_by=user.id));db.flush()
    db.add(SpaceMember(space_id=user.id,user_id=user.id,role='owner',display_name=user.display_name or user.username));db.flush()


def ensure_personal(db):
    """Accounts made by a release without spaces, for example during a rollback."""
    missing=list(db.scalars(select(User).where(User.id.not_in(select(Space.id)))))
    for user in missing:create_personal(db,user)
    return len(missing)
