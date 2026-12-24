"""Write-only credentials, encrypted at rest with a host-owned key."""
import re
from cryptography.fernet import Fernet, InvalidToken
from .config import settings
from .db import Session
from .models import AppSetting


def validate_reference(ref):
    if ref in {'APP_TOKEN','MARKET_INGEST_TOKEN','DATABASE_URL','POSTGRES_PASSWORD','CREDENTIAL_ENCRYPTION_KEY','TELEGRAM_BOT_TOKEN'}:
        raise ValueError('此憑證由專用設定管理，不可作為資料來源金鑰')
    if not re.fullmatch(r'[A-Z][A-Z0-9_]{1,48}',ref) or not (ref.endswith('_API_KEY') or ref.endswith('_TOKEN') or ref=='SEC_USER_AGENT'):
        raise ValueError('請使用 *_API_KEY 或 *_TOKEN 金鑰參照')


def cipher():
    key=settings().credential_encryption_key
    if not key:raise ValueError('請先執行 scripts/configure.sh 並重新啟動後端，以設定憑證加密金鑰')
    try:return Fernet(key.encode())
    except (ValueError,TypeError):raise ValueError('憑證加密金鑰格式不正確') from None


def seal(value):return cipher().encrypt(value.encode()).decode()


def unseal(value):
    try:return cipher().decrypt(value.encode()).decode()
    except InvalidToken:raise ValueError('憑證無法解密，請還原原有加密金鑰或重新輸入憑證') from None


def read_secret(ref):
    with Session() as db:
        row=db.get(AppSetting,'credential:'+ref)
        return unseal(row.value['encrypted']) if row else ''


def save_secret(db,ref,value):
    validate_reference(ref)
    encrypted=seal(value)
    row=db.get(AppSetting,'credential:'+ref)
    if row:row.value={'encrypted':encrypted}
    else:db.add(AppSetting(key='credential:'+ref,value={'encrypted':encrypted}))
