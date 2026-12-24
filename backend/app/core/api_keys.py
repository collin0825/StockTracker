"""Webhook API keys: shown once, stored only as SHA-256."""
import hashlib
import hmac
import secrets

PREFIX='wos_'


def new_key():
    raw=PREFIX+secrets.token_urlsafe(32)
    return raw,hash_key(raw),raw[:10]


def hash_key(raw):return hashlib.sha256(str(raw).encode()).hexdigest()


def same(a,b):return hmac.compare_digest(str(a),str(b))
