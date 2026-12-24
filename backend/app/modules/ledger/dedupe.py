"""Fingerprint de-duplication over a sliding ±window (not fixed time buckets).

Fixed buckets miss duplicates that straddle a boundary (01:59 vs 02:01). Instead the
fingerprint excludes time, and the lookup checks |Δt| <= window under an advisory lock
so two concurrent retries of the same payment cannot both insert.
"""
import hashlib
from datetime import timedelta
from sqlalchemy import select,text
from .models import LedgerTransaction

WINDOW=timedelta(minutes=2)


def fingerprint(space_id,amount,merchant_norm,card_label='',direction='expense'):
    raw='|'.join([space_id,direction,f'{amount:.2f}',merchant_norm,(card_label or '').strip().lower()])
    return hashlib.sha256(raw.encode()).hexdigest()


def lock(db,key):
    db.execute(text('select pg_advisory_xact_lock(hashtextextended(:k,0))'),{'k':key})


def find_duplicate(db,space_id,dedupe_hash,occurred_at,client_ref=None,window=WINDOW):
    """window=None: only the same client_ref counts (the person confirmed it is another purchase)."""
    lock(db,'ledger:'+dedupe_hash)
    if client_ref:
        existing=db.scalar(select(LedgerTransaction).where(LedgerTransaction.space_id==space_id,LedgerTransaction.client_ref==client_ref))
        if existing:return existing
    if window is None:return None
    return db.scalar(select(LedgerTransaction).where(
        LedgerTransaction.space_id==space_id,
        LedgerTransaction.dedupe_hash==dedupe_hash,
        LedgerTransaction.occurred_at>=occurred_at-window,
        LedgerTransaction.occurred_at<=occurred_at+window).order_by(LedgerTransaction.occurred_at).limit(1))
