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
from sqlalchemy import select,func,delete,update,text
from ..db import get_db,now
from . import policy,rls
from .auth import current_user
from .models import Space,SpaceEvent,SpaceMember,User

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
    """The caller's place in a space, or None when there is none to know about. The database opens the space too."""
    if not space_id or space_id==principal.id:rls.allow(db,principal.id);return personal(principal.id)
    if principal.spaces is not None and space_id not in principal.spaces:return None
    found=db.execute(select(SpaceMember.role,Space.name).join(Space,Space.id==SpaceMember.space_id).where(
        SpaceMember.space_id==space_id,SpaceMember.user_id==principal.id,SpaceMember.left_at.is_(None),Space.archived_at.is_(None),Space.kind=='household')).first()
    if not found or found.role not in policy.SPACE_ROLES:return None
    rls.allow(db,space_id);return SpaceContext(space_id,principal.id,found.role,found.name)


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


# ---------- households ----------

ROLE_NAMES={'owner':'擁有者','editor':'編輯者','contributor':'記帳者','viewer':'檢視者'}
INVITE_PREFIX='join_'
INVITE_HOURS=72
INVITE_REFUSED='這個邀請連結無效、已使用過、已過期或已撤銷，請對方重新產生一個'  # one text for all: a guess learns nothing
MAX_HOUSEHOLDS=10
MAX_MEMBERS=20


def log(db,space_id,actor_id,action,summary,target='',accounts=()):
    """For every member to read. A personal ledger has nobody to tell, so nothing is kept there."""
    if space_id!=actor_id:db.add(SpaceEvent(space_id=space_id,actor_id=actor_id,action=action,summary=summary[:500],target=target or '',account_ids=[a for a in accounts if a]))


def active_members(db,space_id):
    return list(db.scalars(select(SpaceMember).where(SpaceMember.space_id==space_id,SpaceMember.left_at.is_(None)).order_by(SpaceMember.joined_at,SpaceMember.user_id)))


def households(db,principal):
    """[(space, own membership)] this caller may use, archived ones included for their owners."""
    q=select(Space,SpaceMember).join(SpaceMember,SpaceMember.space_id==Space.id).where(SpaceMember.user_id==principal.id,SpaceMember.left_at.is_(None),Space.kind=='household').order_by(Space.created_at,Space.id)
    if principal.spaces is not None:q=q.where(Space.id.in_(principal.spaces))
    return [(s,m) for s,m in db.execute(q).all() if not s.archived_at or m.role=='owner']


def names(db,space_id):
    """Everyone who was ever a member, by id: what they recorded keeps their name."""
    return dict(db.execute(select(SpaceMember.user_id,SpaceMember.display_name).where(SpaceMember.space_id==space_id)).all())


def create_household(db,user,name):
    from ..modules.ledger.service import seed_ledger
    owned=db.scalar(select(func.count()).select_from(SpaceMember).join(Space,Space.id==SpaceMember.space_id).where(SpaceMember.user_id==user.id,SpaceMember.left_at.is_(None),Space.kind=='household'))
    if owned>=MAX_HOUSEHOLDS:raise ValueError(f'最多同時參加 {MAX_HOUSEHOLDS} 個共用帳本')
    space=Space(kind='household',name=name,created_by=user.id);db.add(space);db.flush();rls.allow(db,space.id)
    db.add(SpaceMember(space_id=space.id,user_id=user.id,role='owner',display_name=user.display_name or user.username))
    seed_ledger(db,space.id);log(db,space.id,user.id,'space_created',f'建立「{name}」');db.flush()
    return space


def other_owners(db,space_id,user_id):
    return db.scalar(select(func.count()).select_from(SpaceMember).join(User,User.id==SpaceMember.user_id).where(SpaceMember.space_id==space_id,SpaceMember.role=='owner',SpaceMember.left_at.is_(None),SpaceMember.user_id!=user_id,User.active.is_(True)))


def end_membership(db,member):
    """Rights end at once. What the person showed to the household goes back; what they recorded stays."""
    from ..modules.ledger.models import AccountGrant,AccountOwner,LedgerAccount,WebhookKey
    ours=select(LedgerAccount.id).where(LedgerAccount.space_id==member.space_id);theirs=select(LedgerAccount.id).where(LedgerAccount.space_id==member.user_id)
    member.left_at=now()
    db.execute(delete(AccountGrant).where(AccountGrant.grantee_kind=='space',AccountGrant.grantee_id==member.space_id,AccountGrant.account_id.in_(theirs)))
    db.execute(delete(AccountGrant).where(AccountGrant.grantee_kind=='user',AccountGrant.grantee_id==member.user_id,AccountGrant.account_id.in_(ours)))
    db.execute(delete(AccountOwner).where(AccountOwner.user_id==member.user_id,AccountOwner.account_id.in_(ours)))
    db.execute(update(WebhookKey).where(WebhookKey.user_id==member.user_id,WebhookKey.space_id==member.space_id).values(space_id=None,account_id=None))
    db.flush()


LEDGER_TABLES=('ledger.reminders','ledger.invoice_sellers','ledger.statement_passwords','wealth.holdings','wealth.net_worth_snapshots','ledger.transactions','ledger.statement_imports','ledger.merchant_memory','ledger.categories','ledger.accounts')


def purge_ledger(db,space_id):
    """Delete every ledger row of a space. Returns how many rows went, by table."""
    rls.allow(db,space_id);p={'s':space_id};removed={'ledger.statement_lines':db.execute(text('DELETE FROM ledger.statement_lines WHERE import_id IN (SELECT id FROM ledger.statement_imports WHERE user_id=:s)'),p).rowcount}
    db.execute(text('DELETE FROM ledger.settlements WHERE space_id=:s'),p)
    for table in LEDGER_TABLES:removed[table]=db.execute(text(f'DELETE FROM {table} WHERE user_id=:s'),p).rowcount
    return removed


def deletion_plan(db,user):
    """(every household of the person, those that go with the account, those that would be left without an owner)."""
    mine=db.execute(select(Space,SpaceMember).join(SpaceMember,SpaceMember.space_id==Space.id).where(SpaceMember.user_id==user.id,SpaceMember.left_at.is_(None),Space.kind=='household').order_by(Space.created_at,Space.id)).all()
    alone,stuck=[],[]
    for space,member in mine:
        if all(m.user_id==user.id for m in active_members(db,space.id)):alone.append(space)
        elif member.role=='owner' and not other_owners(db,space.id,user.id):stuck.append(space)
    return mine,alone,stuck


def prepare_deletion(db,user,own=False):
    """Before an account is deleted: a household must not be left without anybody who can manage it."""
    mine,alone,stuck=deletion_plan(db,user)
    if stuck:raise ValueError(f'你是「{"」「".join(s.name for s in stuck)}」的唯一擁有者，請先到「家庭共享」把擁有者交給另一位成員，再刪除帳號' if own else '這個帳號是共用帳本的唯一擁有者，請對方先把擁有者交給另一位成員，再刪除帳號')
    rls.allow(db,user.id,*[space.id for space,_ in mine])
    for space,member in mine:
        if space in alone:purge_ledger(db,space.id);db.delete(space)
        else:end_membership(db,member);log(db,space.id,None,'member_left',f'{member.display_name} 的帳號已刪除',user.id)
    db.flush()
