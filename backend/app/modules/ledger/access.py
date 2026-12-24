"""What one person sees of one space's ledger: the exceptions to their role, account by account.

* An owner of a household can show a member less of one account: `read` (transactions, but no
  changes), `balance` (name and balance only) or `none`. Owners always see everything.
* A person can show one of their own accounts to a household, as `balance` or `read`. The account and
  its transactions stay in the personal space, and nobody else can ever change them.

Transactions of accounts someone may not look into are left out of lists and totals, and counted
separately so that the numbers still add up (`queries.hidden_total`).
"""
from dataclasses import dataclass,field
from sqlalchemy import select
from .models import AccountGrant,LedgerAccount

LEVELS={'none':'看不到','balance':'只看餘額','read':'可以看交易'}


@dataclass(frozen=True)
class View:
    space_id:str
    limited:dict=field(default_factory=dict)  # account of this space -> level, when it is less than the role allows
    shared:dict=field(default_factory=dict)   # account from a member's personal space -> level

    @property
    def hidden(self):return frozenset(a for a,level in self.limited.items() if level!='read')

    @property
    def unseen(self):return frozenset(a for a,level in self.limited.items() if level=='none')

    @property
    def rows(self):
        """Arguments of the query functions that read transactions."""
        return {'space_id':self.space_id,'hidden':self.hidden}


def visible_tx(view,tx):return not {tx.account_id,tx.counter_account_id}&view.hidden


def editable(space,view,tx):
    """Contributors change what they recorded themselves; nobody changes an account they only look at."""
    return (space.can('edit_any') or (space.can('edit_own') and tx.created_by==space.user_id)) and not {tx.account_id,tx.counter_account_id}&set(view.limited)


def described(tx):return f'{tx.merchant_raw[:60]} {"+" if tx.direction=="income" else ""}{"NT$" if tx.currency=="TWD" else tx.currency+" "}{tx.amount:,.2f}'.removesuffix('.00')


def grants(db,kind,grantee_id):
    return dict(db.execute(select(AccountGrant.account_id,AccountGrant.level).where(AccountGrant.grantee_kind==kind,AccountGrant.grantee_id==grantee_id)).all())


def whole(db,space_id):
    """Everything in a space, for the nightly snapshot."""
    return View(space_id,{},grants(db,'space',space_id))


def view(db,space):
    if space.personal:return View(space.space_id)
    limited={}
    if space.role!='owner':
        q=select(AccountGrant.account_id,AccountGrant.level).join(LedgerAccount,LedgerAccount.id==AccountGrant.account_id).where(
            AccountGrant.grantee_kind=='user',AccountGrant.grantee_id==space.user_id,LedgerAccount.space_id==space.space_id)
        limited=dict(db.execute(q).all())
    return View(space.space_id,limited,grants(db,'space',space.space_id))
