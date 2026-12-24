"""Who may call what: one table for browser sessions, access tokens and MCP.

A request passes when the caller holds every scope the route needs. A person holds the
scopes of their role; an access token holds the scopes chosen when it was created, and
never more than its owner's role. **Anything not listed here needs `admin`**, so a new
endpoint stays closed until it is classified (tests/test_policy.py checks every route).

Scopes answer "which kind of action". Which *rows* is a separate check: every handler
filters by the caller's user_id. docs/permissions-and-sharing.md describes how shared
household ledgers extend the second check without changing the first.
"""
import re

SCOPES={
    'research:read':'讀取行情、自選股、策略、選股、回測、模擬帳戶與筆記',
    'research:write':'修改自選股、策略、回測、模擬帳戶、監控規則與筆記',
    'ledger:read':'讀取記帳帳戶、分類、交易、對帳與商家記憶',
    'ledger:write':'新增與修改記帳資料',
    'wealth:read':'讀取淨值、持股與預算',
    'wealth:write':'修改持股、保存淨值快照',
    'ai:use':'使用會消耗 AI 額度的功能（顧問、RAG 問答、策略草稿）',
    'admin':'系統管理：模型、Agent、排程、資料來源與全站設定',
}
ROLE_SCOPES={'admin':frozenset(SCOPES),'member':frozenset(SCOPES)-{'admin'}}
READ_ONLY=frozenset(s for s in SCOPES if s.endswith(':read'))
# Not a scope: the route needs a person at a browser (or APP_TOKEN), never a personal token.
SESSION='session'

R,W='GET','POST PUT PATCH DELETE'
_RULES=[
    # ---- own account and user management: a leaked token must not be able to escalate
    (R,r'auth/me',()),
    (R,r'auth/me/(sessions|tokens|tokens/scopes|events)',(SESSION,)),
    (W,r'auth/(logout|me)(/.*)?',(SESSION,)),
    (R+' '+W,r'auth/(users|events)(/.*)?',('admin',SESSION)),
    # ---- everyone's own Telegram bot; a token must not be able to redirect someone's messages
    (R+' '+W,r'me/telegram(/.*)?',(SESSION,)),
    (R+' '+W,r'system/telegram(/.*)?',('admin',SESSION)),
    # ---- shell; job rows are filtered by kind in the handlers
    (R,r'system|health/ready|history/policy|jobs(/[^/]+)?|events|ai/quota|wealth/tools',()),
    (W,r'jobs/[^/]+/(retry|cancel)',()),
    # ---- ledger
    (R+' '+W,r'ledger/(settings|embedding/status|embeddings/rebuild)',('admin',)),
    (W,r'ledger/webhook-keys(/[^/]+)?',('ledger:write',SESSION)),
    (R,r'ledger/.+',('ledger:read',)),
    (W,r'ledger/.+',('ledger:write',)),
    # ---- wealth; the advisor and what-if read spending as well as net worth
    (W,r'wealth/ask',('ai:use','wealth:read','ledger:read')),
    (R,r'wealth/(what-if|questions(/[^/]+)?)',('wealth:read','ledger:read')),
    (R,r'wealth/affordability',('research:read',)),
    (R,r'wealth/(overview|holdings)',('wealth:read',)),
    (W,r'wealth/(snapshots|holdings(/[^/]+)?)',('wealth:write',)),
    # ---- research
    (W,r'market/rag/ask',('ai:use','research:read')),
    (R,r'market/(rag/(search|stats)|quotes/[^/]+|industries)',('research:read',)),
    (R,r'dashboard|instruments(/[^/]+/research)?|screeners|preopen-context|monitor|notes|reports(/[^/]+/chart\.png)?',('research:read',)),
    (R,r'(strategies|strategy-drafts|strategy-scorecard|strategy-signals|screening-runs|backtests|paper/accounts)(/.*)?',('research:read',)),
    (W,r'strategy-drafts',('ai:use','research:write')),
    (W,r'reports/[^/]+/send',('research:write',)),
    (W,r'instruments/[^/]+/(watch|history)|watchlist/order|strategies(/.*)?|backtests|paper/.+|alert-rules(/[^/]+)?|monitor/quotes|notes',('research:write',)),
]
RULES=[(frozenset(methods.split()),re.compile('^/api/v1/(?:'+pattern+')$'),needs) for methods,pattern,needs in _RULES]


def rule_for(method,path):
    """The scopes a route needs, or None when it is not classified."""
    method='GET' if method in ('GET','HEAD','OPTIONS') else method
    for methods,pattern,needs in RULES:
        if method in methods and pattern.match(path):return needs
    return None


def required(method,path):
    needs=rule_for(method,path)
    return ('admin',) if needs is None else needs


def normalize(scopes,role):
    """Validate scopes for a new token; ':write' implies ':read' so tokens are usable."""
    unknown=[s for s in scopes if s not in SCOPES]
    if unknown:raise ValueError('不支援的權限：'+'、'.join(unknown))
    chosen=set(scopes)|{s.replace(':write',':read') for s in scopes if s.endswith(':write')}
    if not chosen:raise ValueError('請至少選擇一項權限')
    beyond=chosen-ROLE_SCOPES.get(role,frozenset())
    if beyond:raise ValueError('你的角色沒有這些權限：'+'、'.join(sorted(beyond)))
    return [s for s in SCOPES if s in chosen]


# ---------- background jobs ----------

def job_module(kind):
    if kind.startswith('ledger_') or kind=='fx_sync':return 'ledger'
    if kind in ('wealth_ask','net_worth_snapshot','budget_alert'):return 'wealth'
    return 'research'


JOB_KINDS={'ledger':('ledger_classify','ledger_embed_memory','fx_sync'),'wealth':('wealth_ask','net_worth_snapshot','budget_alert')}


def hidden_job_kinds(principal):
    """Job kinds whose payload or result belongs to a module this caller cannot read."""
    return [k for module,kinds in JOB_KINDS.items() if not principal.has(module+':read') for k in kinds]
