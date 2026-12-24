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
              '回答數字時請直接引用工具結果，不要自行推估；涉及投資時提醒非投資建議。分類名稱可用「外食」或「餐飲／外食」。'
              '記帳與淨值工具預設讀個人帳本；要讀共用帳本時，先用 spaces 取得 id 再放進 space 參數，並在回答中說明是哪一本帳。')

TOOL_SCOPES={
    'spaces':('ledger:read',),
    'net_worth':('wealth:read',),'net_worth_history':('wealth:read',),'portfolio':('wealth:read',),'budget_status':('ledger:read',),
    'spending_total':('ledger:read',),'spending_breakdown':('ledger:read',),'list_transactions':('ledger:read',),'review_queue':('ledger:read',),'household_balances':('ledger:read',),'categories':('ledger:read',),
    'set_category':('ledger:write',),
    'quote':('research:read',),'affordability':('research:read',),'search_filings':('research:read',),'watchlist_signals':('research:read',),
    'what_if_cut':('ledger:read','research:read'),
}


@dataclass(frozen=True)
class Caller:
    user_id:str
    scopes:frozenset
    principal:object=None   # core.auth.Principal; whose households, and which of them this token may use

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
    """fn(db, user_id); runs in a worker thread with a read session."""
    uid=caller().user_id
    def run():
        with Session() as db:return json_value(fn(db,uid))
    return await anyio.to_thread.run_sync(run)


def place(db,who,space,capability='view'):
    """The ledger a tool works on: membership and role are looked up on every call."""
    from .core import rls,spaces
    if not who.principal:rls.allow(db,who.user_id)
    found=spaces.resolve(db,who.principal,space) if who.principal else spaces.personal(who.user_id) if not space else None
    if not found:raise ValueError('找不到這本帳，或這個權杖不能使用它；請先呼叫 spaces')
    if not found.can(capability):raise ValueError(f'你在「{found.name}」的角色不能做這件事')
    return found


async def ledger(fn,space,capability='view',session=None):
    """fn(db, view, place) on one ledger, as this person sees it."""
    who=caller()
    def run():
        from .modules.ledger import access
        with (session or Session)() as db:
            home=place(db,who,space,capability);return json_value(fn(db,access.view(db,home),home))
    return await anyio.to_thread.run_sync(run)


def q():
    from .modules.wealth import queries
    return queries


@mcp.tool(annotations=READ)
async def spaces()->list:
    """可以使用的帳本：個人帳本與共用帳本的 id、名稱與你的角色。其他工具的 space 參數填這裡的 id，省略就是個人帳本。"""
    who=caller()
    def run(db,uid):
        from .core.spaces import PERSONAL_NAME,ROLE_NAMES,households
        shared=[{'id':s.id,'name':s.name,'role':ROLE_NAMES[m.role]} for s,m in households(db,who.principal) if not s.archived_at] if who.principal else []
        return [{'id':uid,'name':PERSONAL_NAME,'role':ROLE_NAMES['owner']},*shared]
    return await read(run)


@mcp.tool(annotations=READ)
async def net_worth(space:str|None=None)->dict:
    """目前總淨值：現金與證券戶現金、實盤持股市值、信用卡未繳，以及各帳戶餘額。模擬帳戶不計入。"""
    return await ledger(lambda db,v,s:q().net_worth(db,space_id=v.space_id,view=v),space)


@mcp.tool(annotations=READ)
async def net_worth_history(days:int=180,space:str|None=None)->list:
    """每日淨值快照（最多 1100 天），最後一點為即時計算。"""
    return await ledger(lambda db,v,s:q().net_worth_series(db,max(7,min(days,1100)),space_id=v.space_id,view=v),space)


@mcp.tool(annotations=READ)
async def spending_total(start:str|None=None,end:str|None=None,category:str|None=None,space:str|None=None)->dict:
    """某期間支出總額與分類明細。start/end 為 YYYY-MM-DD（預設本月），category 可給「外食」或「餐飲」（含子分類）。"""
    return await ledger(lambda db,v,s:q().spending_total(db,start,end,category,**v.rows),space)


@mcp.tool(annotations=READ)
async def spending_breakdown(group_by:str='category',start:str|None=None,end:str|None=None,category:str|None=None,direction:str='expense',space:str|None=None)->list:
    """分組統計。group_by：category｜parent｜merchant｜month｜day；direction：expense｜income。"""
    return await ledger(lambda db,v,s:q().spending_summary(db,start,end,group_by,category,direction,**v.rows),space)


@mcp.tool(annotations=READ)
async def budget_status(month:str|None=None,space:str|None=None)->list:
    """各分類月預算、已用、剩餘、使用率與步調（pace>1 代表花得比時間快）。month 為 YYYY-MM。"""
    return await ledger(lambda db,v,s:q().budget_status(db,month,**v.rows),space)


@mcp.tool(annotations=READ)
async def list_transactions(start:str|None=None,end:str|None=None,category:str|None=None,merchant:str|None=None,status:str|None=None,limit:int=50,space:str|None=None)->list:
    """交易明細（預設最近 30 天）。status：pending｜classified｜needs_review。"""
    return await ledger(lambda db,v,s:q().list_transactions(db,start,end,category,merchant,status,limit,**v.rows),space)


@mcp.tool(annotations=READ)
async def review_queue(limit:int=50,space:str|None=None)->list:
    """待審核交易，含 AI 建議分類與信心分數。"""
    def run(db,view,home):
        from sqlalchemy import select
        from .modules.ledger.models import LedgerTransaction
        from .modules.ledger.service import tx_view,category_map
        cats=category_map(db,view.space_id)
        rows=db.scalars(select(LedgerTransaction).where(q().visible(**view.rows),LedgerTransaction.status=='needs_review').order_by(LedgerTransaction.occurred_at.desc()).limit(max(1,min(limit,200))))
        return [{k:v[k] for k in ('id','occurred_at','merchant_raw','amount','ai_confidence','suggested_category_name','classify_source')} for v in (tx_view(db,x,cats) for x in rows)]
    return await ledger(run,space)


@mcp.tool(annotations=READ)
async def household_balances(space:str,month:str|None=None)->dict:
    """共用帳本的分帳結果：每人先付、分攤、已還與餘額（正數＝該收回，負數＝該還），以及建議的還款。space 必填，用 spaces 取得。"""
    def run(db,view,home):
        from .modules.ledger.split import balances
        if home.personal:raise ValueError('個人帳本沒有分帳')
        return balances(db,view.space_id,view.hidden,month)
    return await ledger(run,space)


@mcp.tool(annotations=READ)
async def categories(space:str|None=None)->list:
    """所有分類（路徑、類型、月預算）。set_category 需要分類名稱或 id。"""
    def run(db,view,home):
        from sqlalchemy import select
        from .modules.ledger.models import Category
        from .modules.ledger.service import category_map
        paths=category_map(db,view.space_id)
        return [{'id':c.id,'path':paths[c.id]['name'],'kind':c.kind,'monthly_budget':c.monthly_budget} for c in db.scalars(select(Category).where(Category.space_id==view.space_id,Category.archived.is_(False)).order_by(Category.sort))]
    return await ledger(run,space)


@mcp.tool(annotations=WRITE)
async def set_category(transaction_id:str,category:str,apply_to_same_merchant:bool=True,space:str|None=None)->dict:
    """把交易改成指定分類（名稱或 id），並讓系統記住這個商家；只修改分類，不會刪除資料。"""
    def run(db,view,home):
        from fastapi import HTTPException
        from .modules.ledger.classify import correct
        from .modules.ledger.access import described,editable
        from .modules.ledger.router import own_tx
        from .core.spaces import log
        ids=q().resolve_category(db,category,space_id=view.space_id)
        if len(ids)!=1:
            exact=[i for i in ids if i==category]
            if not exact:raise ValueError('分類不明確或不存在，請先呼叫 categories 取得 id')
            ids=exact
        try:tx=own_tx(db,home,transaction_id)
        except HTTPException as exc:raise ValueError(exc.detail)
        tx.version+=1;log(db,home.space_id,home.user_id,'tx_changed',f'{described(tx)}：改分類',tx.id,(tx.account_id,tx.counter_account_id))
        return {'transaction_id':tx.id,'category_id':ids[0],**correct(db,tx,ids[0],apply_to_same_merchant,lambda x:editable(home,view,x))}
    return await ledger(run,space,'edit_own',transaction)


@mcp.tool(annotations=READ)
async def quote(symbol:str)->dict:
    """個股或 ETF 最近一個交易日收盤價（如 0050、2330）。"""
    return await read(lambda db,u:q().quote(db,symbol))


@mcp.tool(annotations=READ)
async def affordability(amount:float,symbol:str='0050')->dict:
    """一筆預算以最近收盤價可買幾股（含最低 20 元手續費估算）。"""
    return await read(lambda db,u:q().affordability(db,amount,symbol))


@mcp.tool(annotations=READ)
async def what_if_cut(category:str,cut_pct:float=20,months:int=3,symbol:str='0050',space:str|None=None)->dict:
    """過去 N 個完整月份某分類平均月支出，刪減 cut_pct% 後每月省下的錢可買幾股。"""
    return await ledger(lambda db,v,s:q().what_if_cut(db,category,cut_pct,months,symbol,**v.rows),space)


@mcp.tool(annotations=READ)
async def portfolio(space:str|None=None)->dict:
    """實盤持股（市值、成本、未實現損益）與模擬帳戶。"""
    return await ledger(lambda db,v,s:q().portfolio(db,user_id=s.user_id,**v.rows),space)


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
    return Caller(principal.id,frozenset(s for s in SCOPES if principal.has(s)),principal)


def caller_for_token(raw):
    """MCP_TOKEN / APP_TOKEN -> system owner; wpat_ token -> its owner and scopes. None when unknown."""
    from .core.auth import token_principal,system_owner,principal_for
    with Session() as db:
        static=settings().mcp_token
        if static and hmac.compare_digest(raw,static):
            owner=system_owner(db);return caller_for(principal_for(owner,'mcp_token',spaces=frozenset())) if owner else None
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
