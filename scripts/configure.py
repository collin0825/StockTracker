from pathlib import Path
import secrets
import base64

root=Path(__file__).resolve().parents[1]
target=root/'.env'
if target.exists():
    content=target.read_text()
    if not any(line.startswith('CREDENTIAL_ENCRYPTION_KEY=') and line.partition('=')[2].strip() for line in content.splitlines()):
        content='\n'.join(line for line in content.splitlines() if not line.startswith('CREDENTIAL_ENCRYPTION_KEY='))+'\nCREDENTIAL_ENCRYPTION_KEY='+base64.urlsafe_b64encode(secrets.token_bytes(32)).decode()+'\n'
        target.write_text(content)
        target.chmod(0o600)
        print('保留現有設定，已新增本機憑證加密金鑰。')
    else:print('.env 已存在，保留現有設定。')
else:
    password=secrets.token_hex(24)
    content=(root/'.env.example').read_text().replace('replace-with-a-long-random-password',password)
    content=content.replace('CREDENTIAL_ENCRYPTION_KEY=','CREDENTIAL_ENCRYPTION_KEY='+base64.urlsafe_b64encode(secrets.token_bytes(32)).decode())
    target.write_text(content)
    target.chmod(0o600)
    print('已建立 .env 與隨機資料庫密碼；LLM、Telegram 與自動排程均維持關閉。')
