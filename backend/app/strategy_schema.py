"""Bounded, declarative strategy language. No expressions or executable code."""
from typing import Literal
from datetime import date
from pydantic import Field,model_validator,ConfigDict
from .schemas import Strict

FACTOR_CATALOG = {
 'trend':('均線多頭排列','技術','布林'), 'breakout':('突破前期高點','技術','布林'),
 'pullback':('多頭趨勢回檔','技術','布林'), 'volume_ratio':('量比（對前20日，不含當日）','技術','倍'),
 'rsi14':('RSI14（簡單平均）','技術','0–100'), 'macd':('MACD柱值','技術','價格'),
 'return20':('20日價格報酬','技術','%'), 'atr_pct':('ATR14／收盤','技術','%'),
 'revenue_yoy':('最新月營收年增率','基本面','%'), 'eps':('最新公告期間EPS','基本面','元'),
 'roe':('來源明列ROE','基本面','%'), 'foreign5':('外資近5交易日買賣超','籌碼','股'),
 'trust5':('投信近5交易日買賣超','籌碼','股'), 'institutional5':('三大法人近5交易日買賣超','籌碼','股'),
 'foreign_streak':('外資連續買超日數（最多20日）','籌碼','日')}
FactorName=Literal['trend','breakout','pullback','volume_ratio','rsi14','macd','return20','atr_pct','revenue_yoy','eps','roe','foreign5','trust5','institutional5','foreign_streak']

class FactorRule(Strict):
    model_config=ConfigDict(extra='forbid',allow_inf_nan=False)
    factor: FactorName
    op: Literal['gt','gte','lt','lte','between']='gte'
    threshold: float=0
    upper: float | None=None
    weight: float=Field(100,gt=0,le=100)
    required: bool=True
    @model_validator(mode='after')
    def valid(self):
        if self.op=='between' and (self.upper is None or self.upper<self.threshold):raise ValueError('區間上限不可小於下限')
        return self

class StrategySpec(Strict):
    universe: Literal['all','watchlist','industry']='all'
    industries: list[str]=Field(default_factory=list,max_length=40)
    mode: Literal['all','any']='all'
    factors: list[FactorRule]=Field(min_length=1,max_length=15)
    fast: int=Field(20,ge=2,le=120)
    slow: int=Field(60,ge=3,le=250)
    breakout_days: int=Field(20,ge=5,le=120)
    min_bars: int=Field(60,ge=60,le=600)
    min_turnover: float=Field(0,ge=0,le=1e12)
    min_score: float=Field(50,ge=0,le=100)
    top_n: int=Field(20,ge=1,le=100)
    stop_pct: float=Field(8,gt=0,le=50)
    target_pct: float=Field(16,gt=0,le=200)
    hold_days: int=Field(20,ge=1,le=120)
    capital: float=Field(1000000,ge=1000,le=1e10)
    risk_pct: float=Field(1,gt=0,le=10)
    max_position_pct: float=Field(20,gt=0,le=100)
    lot_size: int=Field(1000,ge=1,le=1000)
    market_filter: bool=False
    @model_validator(mode='after')
    def valid(self):
        if self.fast>=self.slow:raise ValueError('短均線必須小於長均線')
        if len({x.factor for x in self.factors})!=len(self.factors):raise ValueError('因子不可重複')
        if abs(sum(x.weight for x in self.factors)-100)>.01:raise ValueError('因子權重合計必須為100')
        if self.universe=='industry' and not self.industries:raise ValueError('請指定產業')
        return self

class StrategyInput(Strict):
    name: str=Field(min_length=1,max_length=100)
    description: str=Field('',max_length=2000)
    enabled: bool=True
    spec: StrategySpec
    expected_version: int | None=Field(None,ge=1)

class ScreeningInput(Strict):
    as_of: date | None=None

class StrategyBacktestInput(Strict):
    instrument_id: str
    start: date | None=None
    end: date | None=None
    initial_cash: float | None=Field(None,ge=1000,le=1e10)
    commission_bps: float=Field(14.25,ge=0,le=100)
    sell_tax_bps: float=Field(30,ge=0,le=100)
    slippage_bps: float=Field(10,ge=0,le=500)
    allow_unverified_events: bool=False
    split_ratio: float=Field(.7,ge=.5,le=.9)
    @model_validator(mode='after')
    def valid(self):
        if self.start and self.end and self.start>=self.end:raise ValueError('開始日期必須早於結束日期')
        return self

class StrategyRoute(Strict):
    llm_mode: Literal['local_only','cloud_only','local_then_cloud']='local_only'
    local_provider_id: str | None=None
    cloud_provider_id: str | None=None

class DraftRequest(Strict):
    prompt: str=Field(min_length=2,max_length=2000)
    use_llm: bool=False
    route: StrategyRoute | None=None

TEMPLATES=[
 ('trend','趨勢多頭','均線多頭、成交量與動能，參數可依研究調整。',[
  {'factor':'trend','threshold':1,'weight':50},{'factor':'volume_ratio','threshold':1,'weight':30},{'factor':'rsi14','op':'between','threshold':45,'upper':75,'weight':20}]),
 ('breakout','放量突破','突破前期高點，搭配放量與MACD。',[
  {'factor':'breakout','threshold':1,'weight':50},{'factor':'volume_ratio','threshold':1.5,'weight':30},{'factor':'macd','op':'gt','threshold':0,'weight':20}]),
 ('pullback','趨勢回檔','多頭中回到短均線附近，搭配縮量及RSI。',[
  {'factor':'pullback','threshold':1,'weight':50},{'factor':'volume_ratio','op':'lte','threshold':1.2,'weight':25},{'factor':'rsi14','op':'between','threshold':40,'upper':65,'weight':25}]),
 ('growth','營收成長','月營收年增、公告EPS與均線條件；缺少基本面會列為資料不足。',[
  {'factor':'revenue_yoy','threshold':10,'weight':50},{'factor':'eps','op':'gt','threshold':0,'weight':30},{'factor':'trend','threshold':1,'weight':20}])]
