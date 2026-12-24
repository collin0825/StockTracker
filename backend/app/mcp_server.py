"""Wealth OS as an MCP server, for Claude Desktop / Claude Code (docs/mcp.md).

The tools are the same read-only queries the in-app advisor uses, plus one review
action that only changes a transaction's category. Every call acts as one user:

* `Authorization: Bearer wpat_...` personal access token -> that token's owner, limited to
  the token's scopes (create it under 帳號與登入 → 存取權杖).
* MCP_TOKEN / APP_TOKEN -> the system owner (earliest active admin), every tool.

Each tool needs the scopes in TOOL_SCOPES; tools the caller cannot use are not listed and a
direct call is refused. MCP_READ_ONLY=true removes the write tools for everyone.

Streamable HTTP on MCP_PORT; `--stdio [--user NAME]` for local clients.
"""
import argparse
import hmac
import json
import logging
import sys
import anyio
from contextvars import ContextVar
from dataclasses import dataclass
from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import ToolAnnotations
from .config import settings
from .db import Session,transaction
from .data import json_value

log=logging.getLogger(__name__)
READ=ToolAnnotations(readOnlyHint=True,destructiveHint=False,openWorldHint=False)
WRITE=ToolAnnotations(readOnlyHint=False,destructiveHint=False,idempotentHint=True,openWorldHint=False)
INSTRUCTIONS=('Personal Wealth OS：個人記帳、淨值與台股研究資料。金額單位為新台幣元（外幣帳戶的 balance 是原幣，balance_twd 才是台幣），日期為 Asia/Taipei。'
              '回答數字時請直接引用工具結果，不要自行推估；涉及投資時提醒非投資建議。分類名稱可用「外食」或「餐飲／外食」。')

TOOL_SCOPES={
    'net_worth':('wealth:read',),'net_worth_history':('wealth:read',),'portfolio':('wealth:read',),'budget_status':('ledger:read',),
    'spending_total':('ledger:read',),'spending_breakdown':('ledger:read',),'list_transactions':('ledger:read',),'review_queue':('ledger:read',),'categories':('ledger:read',),
    'set_category':('ledger:write',),
    'quote':('research:read',),'affordability':('research:read',),'search_filings':('research:read',),'watchlist_signals':('research:read',),
    'what_if_cut':('ledger:read','research:read'),
}


@dataclass(frozen=True)
class Caller:
    user_id:str
    scopes:frozenset

    def may(self,tool):
        needs=TOOL_SCOPES.get(tool)  # a tool missing from the table is closed, not open
        if needs is None or (settings().mcp_read_only and any(not s.endswith(':read') for s in needs)):return False
        return self.scopes.issuperset(needs)


CALLER:ContextVar[Caller|None]=ContextVar('wealth_os_mcp_caller',default=None)


def caller():
    who=CALLER.get()
    if not who:raise ValueError('MCP 呼叫未對應到任何使用者')
    return who


class ScopedMCP(FastMCP):
    async def list_tools(self):
        who=caller();return [t for t in await super().list_tools() if who.may(t.name)]

    async def call_tool(self,name,arguments):
        if not caller().may(name):raise ToolError('此存取權杖沒有使用這個工具的權限：'+name)
        return await super().call_tool(name,arguments)


def allowed_hosts():
    extra=[h.strip() for h in settings().mcp_allowed_hosts.split(',') if h.strip()]
    return [form for host in ('127.0.0.1','localhost','mcp',*extra) for form in (host,host+':*')]


mcp=ScopedMCP('wealth-os',instructions=INSTRUCTIONS,host='0.0.0.0',port=settings().mcp_port,stateless_http=True,json_response=True,
            transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=True,allowed_hosts=allowed_hosts(),allowed_origins=['http://127.0.0.1:*','http://localhost:*']))


async def read(fn):
    """fn(db, user_id); runs in a worker thread with a read session. The person's own space has their id."""
    uid=caller().user_id
    def run():
        with Session() as db:return json_value(fn(db,uid))
    return await anyio.to_thread.run_sync(run)


async def write(fn):
    uid=caller().user_id
    def run():
        with transaction() as db:return json_value(fn(db,uid))
    return await anyio.to_thread.run_sync(run)


def q():
    from .modules.wealth import queries
    return queries


@mcp.tool(annotations=READ)
async def net_worth()->dict:
    """目前總淨值：現金與證券戶現金、實盤持股市值、信用卡未繳，以及各帳戶餘額。模擬帳戶不計入。"""
    return await read(lambda db,u:q().net_worth(db,space_id=u))


@mcp.tool(annotations=READ)
async def net_worth_history(days:int=180)->list:
    """每日淨值快照（最多 1100 天），最後一點為即時計算。"""
    return await read(lambda db,u:q().net_worth_series(db,max(7,min(days,1100)),space_id=u))


@mcp.tool(annotations=READ)
async def spending_total(start:str|None=None,end:str|None=None,category:str|None=None)->dict:
    """某期間支出總額與分類明細。start/end 為 YYYY-MM-DD（預設本月），category 可給「外食」或「餐飲」（含子分類）。"""
    return await read(lambda db,u:q().spending_total(db,start,end,category,space_id=u))


@mcp.tool(annotations=READ)
async def spending_breakdown(group_by:str='category',start:str|None=None,end:str|None=None,category:str|None=None,direction:str='expense')->list:
    """分組統計。group_by：category｜parent｜merchant｜month｜day；direction：expense｜income。"""
    return await read(lambda db,u:q().spending_summary(db,start,end,group_by,category,direction,space_id=u))


@mcp.tool(annotations=READ)
async def budget_status(month:str|None=None)->list:
    """各分類月預算、已用、剩餘、使用率與步調（pace>1 代表花得比時間快）。month 為 YYYY-MM。"""
    return await read(lambda db,u:q().budget_status(db,month,space_id=u))


@mcp.tool(annotations=READ)
async def list_transactions(start:str|None=None,end:str|None=None,category:str|None=None,merchant:str|None=None,status:str|None=None,limit:int=50)->list:
    """交易明細（預設最近 30 天）。status：pending｜classified｜needs_review。"""
    return await read(lambda db,u:q().list_transactions(db,start,end,category,merchant,status,limit,space_id=u))


@mcp.tool(annotations=READ)
async def review_queue(limit:int=50)->list:
    """待審核交易，含 AI 建議分類與信心分數。"""
    def run(db,uid):
        from sqlalchemy import select
        from .modules.ledger.models import LedgerTransaction
        from .modules.ledger.service import tx_view,category_map
        cats=category_map(db,uid)
        rows=db.scalars(select(LedgerTransaction).where(LedgerTransaction.space_id==uid,LedgerTransaction.status=='needs_review').order_by(LedgerTransaction.occurred_at.desc()).limit(max(1,min(limit,200))))
        return [{k:v[k] for k in ('id','occurred_at','merchant_raw','amount','ai_confidence','suggested_category_name','classify_source')} for v in (tx_view(db,x,cats) for x in rows)]
    return await read(run)


@mcp.tool(annotations=READ)
async def categories()->list:
    """所有分類（路徑、類型、月預算）。set_category 需要分類名稱或 id。"""
    def run(db,uid):
        from sqlalchemy import select
        from .modules.ledger.models import Category
        from .modules.ledger.service import category_map
        paths=category_map(db,uid)
        return [{'id':c.id,'path':paths[c.id]['name'],'kind':c.kind,'monthly_budget':c.monthly_budget} for c in db.scalars(select(Category).where(Category.space_id==uid,Category.archived.is_(False)).order_by(Category.sort))]
    return await read(run)


@mcp.tool(annotations=WRITE)
async def set_category(transaction_id:str,category:str,apply_to_same_merchant:bool=True)->dict:
    """把交易改成指定分類（名稱或 id），並讓系統記住這個商家；只修改分類，不會刪除資料。"""
    def run(db,uid):
        from sqlalchemy import select
        from .modules.ledger.models import LedgerTransaction
        from .modules.ledger.classify import correct
        ids=q().resolve_category(db,category,space_id=uid)
        if len(ids)!=1:
            exact=[i for i in ids if i==category]
            if not exact:raise ValueError('分類不明確或不存在，請先呼叫 categories 取得 id')
            ids=exact
        tx=db.scalar(select(LedgerTransaction).where(LedgerTransaction.id==transaction_id,LedgerTransaction.space_id==uid).with_for_update())
        if not tx:raise ValueError('找不到交易')
        return {'transaction_id':tx.id,'category_id':ids[0],**correct(db,tx,ids[0],apply_to_same_merchant)}
    return await write(run)


@mcp.tool(annotations=READ)
async def quote(symbol:str)->dict:
    """個股或 ETF 最近一個交易日收盤價（如 0050、2330）。"""
    return await read(lambda db,u:q().quote(db,symbol))


@mcp.tool(annotations=READ)
async def affordability(amount:float,symbol:str='0050')->dict:
    """一筆預算以最近收盤價可買幾股（含最低 20 元手續費估算）。"""
    return await read(lambda db,u:q().affordability(db,amount,symbol))


@mcp.tool(annotations=READ)
async def what_if_cut(category:str,cut_pct:float=20,months:int=3,symbol:str='0050')->dict:
    """過去 N 個完整月份某分類平均月支出，刪減 cut_pct% 後每月省下的錢可買幾股。"""
    return await read(lambda db,u:q().what_if_cut(db,category,cut_pct,months,symbol,space_id=u))


@mcp.tool(annotations=READ)
async def portfolio()->dict:
    """實盤持股（市值、成本、未實現損益）與模擬帳戶。"""
    return await read(lambda db,u:q().portfolio(db,space_id=u,user_id=u))


@mcp.tool(annotations=READ)
async def search_filings(query:str,symbol:str|None=None,days:int|None=None,limit:int=8)->list:
    """搜尋重大訊息與新聞段落（bge-m3 語意檢索，server 不可用時改用關鍵字），附來源網址與日期。"""
    def run(db,uid):
        from .modules.market import rag
        iid=q().find_instrument(db,symbol).id if symbol else None
        return rag.search(db,query,iid,limit,days)
    return await read(run)


@mcp.tool(annotations=READ)
async def watchlist_signals()->list:
    """你的自選股最近交易日的條件選股結果（是否符合、分數與資料日期）。"""
    def run(db,uid):
        from .data import screener
        from .research_context import watch_ids
        from .strategy_service import completed_session
        day=str(completed_session(db))
        return [x for x in screener(db,instrument_ids=watch_ids(db,uid)) if str(x.get('date'))==day]
    return await read(run)


def caller_for(principal):
    from .core.policy import SCOPES
    return Caller(principal.id,frozenset(s for s in SCOPES if principal.has(s)))


def caller_for_token(raw):
    """MCP_TOKEN / APP_TOKEN -> system owner; wpat_ token -> its owner and scopes. None when unknown."""
    from .core.auth import token_principal,system_owner,principal_for
    with Session() as db:
        static=settings().mcp_token
        if static and hmac.compare_digest(raw,static):
            owner=system_owner(db);return caller_for(principal_for(owner,'mcp_token')) if owner else None
        principal=token_principal(db,raw)
        return caller_for(principal) if principal and principal.id and not principal.must_change_password else None


class BearerGuard:
    """Reject HTTP requests without a valid bearer token and bind the caller for the tools."""
    def __init__(self,app):self.app=app

    async def __call__(self,scope,receive,send):
        if scope['type']=='http':
            given=dict(scope.get('headers') or []).get(b'authorization',b'').decode('latin-1')
            who=await anyio.to_thread.run_sync(caller_for_token,given[7:].strip()) if given.startswith('Bearer ') else None
            if not who:
                body=json.dumps({'error':'unauthorized'}).encode()
                await send({'type':'http.response.start','status':401,'headers':[(b'content-type',b'application/json'),(b'www-authenticate',b'Bearer')]})
                await send({'type':'http.response.body','body':body});return
            token=CALLER.set(who)
            try:await self.app(scope,receive,send)
            finally:CALLER.reset(token)
            return
        await self.app(scope,receive,send)


def http_app():
    return BearerGuard(mcp.streamable_http_app())


def main():
    parser=argparse.ArgumentParser(description='Wealth OS MCP server')
    parser.add_argument('--stdio',action='store_true',help='serve over stdio for a local MCP client')
    parser.add_argument('--user',help='username the stdio session acts as (default: system owner)')
    args=parser.parse_args()
    logging.basicConfig(level=logging.INFO,stream=sys.stderr)
    if args.stdio:
        from sqlalchemy import select
        from .core.auth import system_owner,principal_for
        from .core.models import User
        with Session() as db:
            user=db.scalar(select(User).where(User.username==args.user.lower(),User.active.is_(True))) if args.user else system_owner(db)
        if not user:raise SystemExit('找不到可用的帳號；請先建立使用者或指定 --user')
        CALLER.set(caller_for(principal_for(user,'stdio')))
        mcp.run('stdio');return
    import uvicorn
    uvicorn.run(http_app(),host='0.0.0.0',port=settings().mcp_port,log_level='info')


if __name__=='__main__':main()
