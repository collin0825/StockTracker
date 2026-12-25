"""What opens the PDF statements of a card. Encrypted at rest, only ever used to open a file: not shown, not logged, not told to a model."""
from sqlalchemy import select
from ...credentials import seal,unseal
from ...db import now
from ..ledger.models import StatementPassword


def save(db,account,password):
    """An empty one takes it out again."""
    row=db.get(StatementPassword,account.id)
    if not password:
        if row:db.delete(row)
    elif row:row.encrypted=seal(password);row.updated_at=now()
    else:db.add(StatementPassword(account_id=account.id,space_id=account.space_id,encrypted=seal(password)))
    db.flush()


def stored(db,space_id):
    """The accounts that have one."""
    return set(db.scalars(select(StatementPassword.account_id).where(StatementPassword.space_id==space_id)))


def known(db,accounts):
    """[(account, password)]. Most people have the same one for every bank: each is tried once."""
    found={}
    for row in db.scalars(select(StatementPassword).where(StatementPassword.account_id.in_([a.id for a in accounts])).order_by(StatementPassword.updated_at.desc())):
        try:found.setdefault(unseal(row.encrypted),[]).append(row.account_id)
        except ValueError:continue   # made with another key: has to be typed again
    return [(ids[0] if len(ids)==1 else None,password) for password,ids in found.items()]
