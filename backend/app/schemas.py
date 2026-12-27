from datetime import date, datetime
from decimal import Decimal
from typing import Literal,Annotated
from pydantic import BaseModel, Field, ConfigDict, model_validator,field_validator
from zoneinfo import ZoneInfo


class Strict(BaseModel):
    model_config = ConfigDict(extra='forbid')


class SecretInput(Strict):
    value: str = Field(min_length=1,max_length=2000)


class HistoryRequest(Strict):
    months: int | None = Field(None,ge=1,le=36)


class BotTokenInput(Strict):
    bot_token: str = Field(min_length=20,max_length=200)

    @field_validator('bot_token',mode='before')
    @classmethod
    def trim_token(cls,value):return str(value or '').strip()


class AlertConnectInput(Strict):
    purpose: Literal['alerts','join']


class AlertLevelInput(Strict):
    level: Literal['warning','info'] | None = None
    runs: Literal['all','problems','none'] | None = None   # what came of a scheduled flow


class TelegramInput(Strict):
    enabled: bool = False
    include_charts: bool = True
    chat_id: str = Field('',max_length=100,pattern=r'^$|^-?[0-9]{1,30}$|^@[A-Za-z0-9_]{5,64}$')
    bot_token: str = Field('',max_length=200)
    clear_token: bool = False
    # What this person's own bot sends. System alerts only ever go to administrators.
    reports: bool = True
    budget_alerts: bool = True
    system_alerts: bool = True
    reminders: bool = True
    system_alert_level: Literal['warning','info'] = 'warning'
    # Bookkeeping by message; None = leave as it is.
    chat: bool | None = None
    show_balances: bool = False
    ledger: str | None = Field(None,max_length=36)  # where messages are recorded; '' = the personal ledger, None = as it is

    @field_validator('bot_token','chat_id',mode='before')
    @classmethod
    def trim_values(cls,value):return str(value or '').strip()


class ModelListInput(Strict):
    kind: Literal['ollama','gemini','openai','claude']
    base_url: str
    key_ref: str = ''
    api_key: str = Field('',max_length=2000)


class LLMFlagsInput(Strict):
    enabled: bool
    allow_paid_llm: bool = False


class RetentionInput(Strict):
    enabled: bool = True
    news_days: int = Field(180,ge=7,le=1095)
    digest_days: int = Field(30,ge=1,le=180)
    report_days: int = Field(365,ge=7,le=3650)
    screening_days: int = Field(90,ge=7,le=1095)
    signal_days: int = Field(730,ge=30,le=3650)
    cleanup_time: str = Field('03:20',pattern=r'^(?:[01]\d|2[0-3]):[0-5]\d$')


class BackupInput(Strict):
    often: Literal['daily','weekly','off'] = 'daily'
    weekday: int = Field(6,ge=0,le=6)   # Monday is 0
    time: str = Field('04:00',pattern=r'^(?:[01]\d|2[0-3]):[0-5]\d$')
    daily: int = Field(7,ge=2,le=60)
    weekly: int = Field(4,ge=0,le=52)


class SchedulerInput(Strict):
    enabled: bool
    catch_up: Literal['day','off',1,3,6,12] | None = None


class BacktestRequest(Strict):
    instrument_id: str
    strategy: Literal['ma_cross', 'breakout'] = 'ma_cross'
    start: date | None = None
    end: date | None = None
    fast: int = Field(20, ge=2, le=120)
    slow: int = Field(60, ge=3, le=250)
    initial_cash: float = Field(1_000_000, ge=1000, le=1e10)
    commission_bps: float = Field(14.25, ge=0, le=100)
    sell_tax_bps: float = Field(30, ge=0, le=100)
    slippage_bps: float = Field(10, ge=0, le=500)
    lot_size: int = Field(1000, ge=1, le=1000)
    allocation: float = Field(0.9, gt=0, le=1)
    max_volume_fraction: float = Field(0.01, gt=0, le=0.1)
    allow_unverified_events: bool = False

    @model_validator(mode='after')
    def valid(self):
        if self.fast >= self.slow:
            raise ValueError('短均線／突破區間必須小於長均線／出場區間')
        if self.start and self.end and self.start >= self.end:
            raise ValueError('開始日期必須早於結束日期')
        return self


class ProviderInput(Strict):
    name: str = Field(min_length=1, max_length=100)
    kind: Literal['ollama', 'gemini', 'openai', 'claude']
    base_url: str
    model: str = Field('', max_length=150)
    key_ref: str = Field('', pattern=r'^[A-Z0-9_]*$')
    enabled: bool = False
    thinking: bool = False
    context_tokens: int = Field(8192,ge=4096,le=65536)
    is_free: bool = False
    input_price: Decimal = Field(0, ge=0, le=10000)
    output_price: Decimal = Field(0, ge=0, le=10000)
    max_input_tokens: int = Field(6000, ge=100, le=128000)
    max_output_tokens: int = Field(1500, ge=-1, le=16000)
    daily_calls: int = Field(6, ge=1, le=1000)
    timeout_seconds: int = Field(60, ge=5, le=600)

    @model_validator(mode='after')
    def valid_key_reference(self):
        if self.max_output_tokens==-1 and (self.kind!='ollama' or not self.is_free):raise ValueError('不限制輸出僅適用免費地端Ollama')
        if self.max_output_tokens!=-1 and self.max_output_tokens<100:raise ValueError('輸出上限至少100 Token，地端可選不限制')
        if self.key_ref in {'APP_TOKEN','MARKET_INGEST_TOKEN','DATABASE_URL','POSTGRES_PASSWORD','TELEGRAM_BOT_TOKEN','CREDENTIAL_ENCRYPTION_KEY'}:raise ValueError('不得使用系統內部密鑰作為模型金鑰')
        if self.key_ref and not (self.key_ref.endswith('_API_KEY') or self.key_ref.endswith('_TOKEN')):raise ValueError('請使用 *_API_KEY 或 *_TOKEN 金鑰參照')
        return self


class AgentPatch(Strict):
    enabled: bool | None = None
    llm_enabled: bool | None = None
    provider_id: str | None = None
    config: dict | None = None


class AccountInput(Strict):
    name: str = Field(min_length=1, max_length=100)
    initial_cash: Decimal = Field(1_000_000, ge=1000, le=1e10)


class OrderInput(Strict):
    instrument_id: str
    side: Literal['buy', 'sell']
    quantity: int = Field(ge=1, le=10_000_000)
    reason: str = Field('', max_length=2000)


class RuleInput(Strict):
    instrument_id: str
    direction: Literal['above', 'below']
    price: Decimal = Field(gt=0)
    cooldown_minutes: int = Field(30, ge=1, le=1440)


class QuoteInput(Strict):
    instrument_id: str
    price: Decimal = Field(gt=0)
    event_time: datetime
    mode: Literal['replay', 'live'] = 'replay'


class NoteInput(Strict):
    instrument_id: str
    content: str = Field(min_length=1, max_length=10000)


class Finding(Strict):
    topic: str = Field(max_length=30)
    summary: str = Field(max_length=100)
    evidence_ids: list[str] = Field(min_length=1,max_length=2)
    counterpoints: list[Annotated[str,Field(max_length=100)]] = Field(max_length=2)
    invalidation: str = Field(max_length=80)


class ResearchOutput(Strict):
    summary: str = Field(max_length=180)
    observations: list[Finding] = Field(max_length=3)
    missing_data: list[Annotated[str,Field(max_length=100)]] = Field(max_length=3)

    # For the checks of llm.py: the evidence each finding rests on, and everything the model said in its own words.
    def quoted(self):return [x.evidence_ids for x in self.observations]
    def words(self):return [self.summary,*self.missing_data,*(t for x in self.observations for t in (x.topic,x.summary,x.invalidation,*x.counterpoints))]


class SourceInput(Strict):
    name: str = Field(min_length=1,max_length=120)
    group: Literal['TW','US','GLOBAL','NEWS'] = 'TW'
    url: str
    access: Literal['api','rss','html'] = 'api'
    enabled: bool = False
    key_ref: str = Field('',pattern=r'^[A-Z0-9_]*$')
    license_url: str = ''
    cost_tier: Literal['free','conditional_free'] = 'free'
    config: dict = Field(default_factory=dict)

    @model_validator(mode='after')
    def valid_source(self):
        if self.key_ref in {'APP_TOKEN','MARKET_INGEST_TOKEN','DATABASE_URL','POSTGRES_PASSWORD','TELEGRAM_BOT_TOKEN','CREDENTIAL_ENCRYPTION_KEY'}:raise ValueError('不得將系統內部密鑰傳給資料來源')
        if self.key_ref and not (self.key_ref.endswith('_API_KEY') or self.key_ref.endswith('_TOKEN') or self.key_ref=='SEC_USER_AGENT'):
            raise ValueError('金鑰參照需使用 *_API_KEY 或 *_TOKEN 環境變數')
        return self


class RefreshInput(Strict):
    flow_id: str | None=Field(None,max_length=36)
    deliver: bool = False


class ScheduleInput(Strict):
    name: str = Field(min_length=1,max_length=100)
    event_id: str | None = None
    enabled: bool = True
    time: str = Field(pattern=r'^(?:[01]\d|2[0-3]):[0-5]\d$')
    timezone: str = 'Asia/Taipei'
    weekdays: list[int] = Field(default_factory=lambda:list(range(7)))
    trading_days_only: bool = False
    action: Literal['event','agent_run','sync','report','send_report','quality','paper_process','event_digest','history_plan','retention_cleanup']
    source_ids: list[str] = Field(default_factory=list)
    cutoff_time: str = Field('08:20',pattern=r'^(?:[01]\d|2[0-3]):[0-5]\d$')
    deadline_time: str = Field('08:50',pattern=r'^(?:[01]\d|2[0-3]):[0-5]\d$')
    config: dict = Field(default_factory=dict)

    @model_validator(mode='after')
    def valid_schedule(self):
        if self.action=='event' and not self.event_id:raise ValueError('請選擇要觸發的事件')
        if self.action=='agent_run':
            ids=self.config.get('agent_ids',[])
            if not isinstance(ids,list) or not ids or len(ids)!=len(set(ids)) or any(x not in [f'A{i}' for i in range(1,9)] for x in ids):raise ValueError('請選擇A1到A8的觸發對象，不可重複')
            if 'A7' in ids:
                delivery=self.config.get('delivery_time','')
                import re
                if not re.fullmatch(r'(?:[01]\d|2[0-3]):[0-5]\d',delivery) or not self.time<=self.cutoff_time<delivery<self.deadline_time:raise ValueError('開始整理時間 ≤ 資料截止 < 寄送時間 < 最晚截止')
            for aid,route in self.config.get('agent_routes',{}).items():
                if aid not in ('A3','A6'):raise ValueError('只有A3與A6使用模型路由')
                mode=route.get('llm_mode')
                if mode not in ('cloud_only','local_only','local_then_cloud'):raise ValueError('請選擇模型執行方式')
                if mode in ('local_only','local_then_cloud') and not route.get('local_provider_id'):raise ValueError('請選擇地端模型')
                if mode in ('cloud_only','local_then_cloud') and not route.get('cloud_provider_id'):raise ValueError('請選擇雲端模型')
        if self.config.get('run_date'):
            try:date.fromisoformat(self.config['run_date'])
            except (ValueError,TypeError):raise ValueError('指定日期需為 YYYY-MM-DD')
        if self.config.get('skip_dates'):
            try:
                if not isinstance(self.config['skip_dates'],list):raise ValueError()
                for value in self.config['skip_dates']:date.fromisoformat(value)
            except (ValueError,TypeError):raise ValueError('例外日期需為 YYYY-MM-DD 清單')
        if not isinstance(self.config.get('local_only',False),bool):raise ValueError('地端模型限制必須為布林值')
        if self.config.get('llm_mode') and self.config['llm_mode'] not in ('cloud_only','local_only','local_then_cloud'):raise ValueError('請選擇只雲端、只地端或地端後雲端備援')
        if self.config.get('llm_mode') in ('local_only','local_then_cloud') and not self.config.get('local_provider_id'):raise ValueError('請選擇地端模型配置')
        if self.config.get('llm_mode') in ('cloud_only','local_then_cloud') and not self.config.get('cloud_provider_id'):raise ValueError('請選擇雲端模型配置')
        if not isinstance(self.config.get('after_us_close',False),bool):raise ValueError('美股收盤觸發設定需為布林值')
        if not isinstance(self.config.get('us_close_offset_minutes',15),int) or not 5<=self.config.get('us_close_offset_minutes',15)<=120:raise ValueError('美股收盤後延遲需為5到120分鐘')
        try:ZoneInfo(self.timezone)
        except Exception:raise ValueError('不支援的 IANA 時區')
        if not self.weekdays or any(x not in range(7) for x in self.weekdays):raise ValueError('請選擇有效的星期')
        if self.action in ('report','send_report') and not self.cutoff_time<=self.time<self.deadline_time:
            raise ValueError('報告資料截止時間 ≤ 執行時間 < 當日發送截止時間')
        return self


class WorkflowEventInput(Strict):
    name: str = Field(min_length=1,max_length=120)
    description: str = Field('',max_length=1500)
    enabled: bool = True
    agent_ids: list[str] = Field(min_length=1,max_length=8)
    source_ids: list[str] = Field(default_factory=list)
    config: dict = Field(default_factory=dict)

    @model_validator(mode='after')
    def valid_event(self):
        if len(set(self.agent_ids))!=len(self.agent_ids) or any(x not in [f'A{i}' for i in range(1,9)] for x in self.agent_ids):raise ValueError('Agent需為A1至A8且不可重複')
        for key,default in [('collection_minutes',10),('delivery_minutes',40),('deadline_minutes',50)]:
            value=self.config.get(key,default)
            if not isinstance(value,int) or not 0<=value<=180:raise ValueError('事件時間間隔需為0到180分鐘')
        if 'A7' in self.agent_ids and not self.config.get('collection_minutes',10)<self.config.get('delivery_minutes',40)<self.config.get('deadline_minutes',50):raise ValueError('資料整理間隔 < 寄送間隔 < 最晚截止間隔')
        for aid,route in self.config.get('agent_routes',{}).items():
            if aid not in ('A3','A6') or route.get('llm_mode') not in ('cloud_only','local_only','local_then_cloud'):raise ValueError('A3與A6可設定三種模型路由')
            mode=route['llm_mode']
            if mode in ('local_only','local_then_cloud') and not route.get('local_provider_id'):raise ValueError('請指定地端模型')
            if mode in ('cloud_only','local_then_cloud') and not route.get('cloud_provider_id'):raise ValueError('請指定雲端模型')
        return self


class BookLevel(Strict):
    price: Decimal = Field(gt=0)
    volume: int = Field(ge=0)


class MarketQuoteInput(Strict):
    instrument_id: str
    source: str = Field(min_length=1,max_length=100)
    mode: Literal['live','delayed','replay']
    last_price: Decimal | None = Field(default=None,gt=0)
    event_time: datetime
    price_time: datetime | None = None
    bids: list[BookLevel] = Field(default_factory=list,max_length=5)
    asks: list[BookLevel] = Field(default_factory=list,max_length=5)
    volume_unit: Literal['shares','lots'] = 'lots'
    delay_seconds: int = Field(0,ge=0)

    @model_validator(mode='after')
    def quote_valid(self):
        if not self.event_time.tzinfo or (self.price_time and not self.price_time.tzinfo):raise ValueError('報價時間必須帶時區')
        if any(self.bids[i].price<self.bids[i+1].price for i in range(len(self.bids)-1)):raise ValueError('委買須由高到低排序')
        if any(self.asks[i].price>self.asks[i+1].price for i in range(len(self.asks)-1)):raise ValueError('委賣須由低到高排序')
        if self.mode=='live' and self.delay_seconds:raise ValueError('有延遲的來源請標示 delayed')
        return self
