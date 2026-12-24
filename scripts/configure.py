"""Create .env on first run; on later runs only fill generated secrets that are still empty."""
from pathlib import Path
import secrets
import base64

root=Path(__file__).resolve().parents[1]
target=root/'.env'
GENERATED={
    'CREDENTIAL_ENCRYPTION_KEY':lambda:base64.urlsafe_b64encode(secrets.token_bytes(32)).decode(),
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
        if 'INITIAL_ADMIN_PASSWORD' in added:print('首次登入：帳號 admin，密碼見 .env 的 INITIAL_ADMIN_PASSWORD（登入後會要求變更）。')
    else:print('.env 已存在，保留現有設定。')
else:
    password=secrets.token_hex(24)
    content=(root/'.env.example').read_text().replace('replace-with-a-long-random-password',password)
    content,_=fill(content)
    target.write_text(content)
    target.chmod(0o600)
    print('已建立 .env 與隨機密碼；LLM、Telegram 與自動排程均維持關閉。')
