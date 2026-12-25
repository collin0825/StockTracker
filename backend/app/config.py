from functools import lru_cache
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=('../.env','.env'), extra='ignore')
    database_url: str = 'postgresql+psycopg://twstock:twstock@127.0.0.1:55432/twstock'
    # The application signs in as the limited role `wos_app` (core/rls.py); off: as the user of DATABASE_URL.
    db_rls: bool = True
    app_token: str = ''
    llm_enabled: bool = False
    allow_paid_llm: bool = False
    telegram_enabled: bool = False
    telegram_bot_token: str = ''
    telegram_chat_id: str = ''
    # Another address only for a self-hosted Bot API server or tests.
    telegram_api_url: str = 'https://api.telegram.org'
    finmind_token: str = ''
    alpha_vantage_api_key: str = ''
    fred_api_key: str = ''
    openai_api_key: str = ''
    gemini_api_key: str = ''
    anthropic_api_key: str = ''
    ollama_base_url: str = ''
    llm_extra_hosts: str = ''
    data_extra_hosts: str = ''
    scheduler_enabled: bool = False
    timezone: str = 'Asia/Taipei'
    cors_origins: str = 'http://127.0.0.1:5173,http://localhost:5173'
    request_timeout: int = 20
    sec_user_agent: str = ''
    market_ingest_token: str = ''
    credential_encryption_key: str = ''
    # Database backups (core/backup.py). Only the `backup` service sees the folder; compose.yaml mounts BACKUP_DIR there.
    backup_folder: str = '/backups'
    backup_encryption_key: str = ''
    # Say so once BACKUP_DIR is a disk, NAS or synced folder outside this computer; until then the page warns.
    backup_offsite: bool = False
    # Embeddings run on a separate server (docs/embedding-server.md). The base URL
    # falls back to OLLAMA_BASE_URL; the vector columns are fixed at 1024 dims.
    embedding_base_url: str = ''
    embedding_model: str = 'bge-m3'
    embedding_dim: int = 1024
    embedding_api_key: str = ''
    embedding_timeout_seconds: float = 10
    metrics_port: int = 0
    # Set for the scheduler, which forwards firing rules to the administrators' Telegram (core/alerts.py).
    prometheus_url: str = ''
    # External MCP servers on a private network, by host name (comma separated); public hosts need nothing.
    mcp_extra_hosts: str = ''
    mcp_token: str = ''
    mcp_port: int = 8090
    # Drop every write tool whatever the token allows; extra Host headers to accept (comma separated,
    # e.g. a Tailscale name). Loopback names are always accepted.
    mcp_read_only: bool = False
    mcp_allowed_hosts: str = ''
    # Login (docs/auth.md). The initial admin is created once, only while no account exists.
    initial_admin_username: str = 'admin'
    initial_admin_password: str = ''
    session_hours: int = 12
    session_remember_days: int = 30
    session_remember_idle_days: int = 7
    # auto: Secure cookie when the request arrived over HTTPS (X-Forwarded-Proto); true/false to force.
    cookie_secure: str = 'auto'
    # More addresses or networks whose X-Forwarded-For is believed, comma separated. The host itself and the
    # container networks need no entry (core/net.py); never add a network people sit on.
    trusted_proxies: str = ''


@lru_cache
def settings():
    return Settings()
