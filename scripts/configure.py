"""Create .env, or the file that is named, on first run; on later runs only fill generated secrets that are still empty."""
from pathlib import Path
import secrets
import base64
import sys

root=Path(__file__).resolve().parents[1]
target=Path(sys.argv[1]) if len(sys.argv)>1 else root/'.env'
if len(sys.argv)>2:kind=sys.argv[2]
elif target.name.startswith('feature.'):kind='feature'
elif target.name.startswith('dev.'):kind='dev'
else:kind='prod'
if kind not in ('feature','dev','prod'):raise SystemExit('設定檔類型僅支援 feature、dev 或 prod：'+kind)
template=root/'config'/f'{kind}.env.example'


def age_key():
    """A key as `age-keygen` makes it (32 random bytes in Bech32), so that any copy of age can open a backup."""
    def step(value,digit):
        top=value>>25;value=(value&0x1ffffff)<<5^digit
        for i,g in enumerate((0x3b6a57b2,0x26508e6d,0x1ea119fa,0x3d4233dd,0x2a1462b3)):value^=g if top>>i&1 else 0
        return value
    prefix='age-secret-key-';number=int.from_bytes(secrets.token_bytes(32))<<4;data=[number>>5*i&31 for i in reversed(range(52))];check=1
    for digit in [ord(c)>>5 for c in prefix]+[0]+[ord(c)&31 for c in prefix]+data+[0]*6:check=step(check,digit)
    check^=1;data+=[check>>5*i&31 for i in reversed(range(6))]
    return (prefix+'1'+''.join('qpzry9x8gf2tvdw0s3jn54khce6mua7l'[x] for x in data)).upper()


GENERATED={
    'CREDENTIAL_ENCRYPTION_KEY':lambda:base64.urlsafe_b64encode(secrets.token_bytes(32)).decode(),
    'BACKUP_ENCRYPTION_KEY':age_key,
    'GRAFANA_ADMIN_PASSWORD':lambda:secrets.token_urlsafe(18),
    'MCP_TOKEN':lambda:secrets.token_urlsafe(32),
    # Used once, only while no account exists; the admin must change it at first login.
    'INITIAL_ADMIN_PASSWORD':lambda:secrets.token_urlsafe(15),
}


def fill(content):
    lines=content.splitlines();added=[]
    for key,make in GENERATED.items():
        current=[x for x in lines if x.startswith(key+'=')]
        if current and current[-1].partition('=')[2].strip():continue
        lines=[x for x in lines if not x.startswith(key+'=')]+[key+'='+make()]
        added.append(key)
    return '\n'.join(lines)+'\n',added


if target.exists():
    content,added=fill(target.read_text())
    if added:
        target.write_text(content);target.chmod(0o600)
        print('保留現有設定，已補上：'+'、'.join(added))
        if 'BACKUP_ENCRYPTION_KEY' in added:print('請把 '+target.name+' 的 BACKUP_ENCRYPTION_KEY 與 CREDENTIAL_ENCRYPTION_KEY 另外保管一份，否則備份救不回來（docs/backup.md）。')
        if 'INITIAL_ADMIN_PASSWORD' in added:print('首次登入：帳號 admin，密碼見 '+target.name+' 的 INITIAL_ADMIN_PASSWORD（登入後會要求變更）。')
    else:print(target.name+' 已存在，保留現有設定。')
else:
    if not template.is_file():raise SystemExit('找不到設定檔範本：'+str(template))
    password=secrets.token_hex(24)
    content=template.read_text().replace('replace-with-a-long-random-password',password)
    content,_=fill(content)
    target.write_text(content)
    target.chmod(0o600)
    print('已從 '+template.name+' 建立 '+target.name+' 與隨機密碼；LLM、Telegram 與自動排程均維持關閉。')
