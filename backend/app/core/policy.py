"""Who may call what: one table for browser sessions, access tokens and MCP.

A request passes when the caller holds every scope the route needs. A person holds the
scopes of their role minus those an administrator switched off for them (users.disabled_scopes);
an access token holds the scopes chosen when it was created, and never more than its owner. **Anything not listed here needs `admin`**, so a new
endpoint stays closed until it is classified (tests/test_policy.py checks every route).

Scopes answer "which kind of action". Which *rows* is a separate check: a handler filters by the
caller's user_id, or, for a ledger, by a space (core/spaces.py). The last column says what the
caller must be able to do *in that space*; a ledger route without it needs `own`.
docs/permissions-and-sharing.md has the whole design.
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
READ_ONLY=frozenset(s for s in SCOPES if s.endswith(':read'))
ROLE_SCOPES={'admin':frozenset(SCOPES),'member':frozenset(SCOPES)-{'admin'},'viewer':READ_ONLY}
MODULES={'research':'台股研究','ledger':'記帳','wealth':'淨值與持股','ai':'AI 功能'}
# Not a scope: the route needs a person at a browser (or APP_TOKEN), never a personal token.
SESSION='session'

# What a member of a space may do. edit_own still needs a check of who recorded the row.
SPACE_ROLES={
    'owner':frozenset({'view','add','edit_own','edit_any','manage','own'}),
    'editor':frozenset({'view','add','edit_own','edit_any','manage'}),
    'contributor':frozenset({'view','add','edit_own'}),
    'viewer':frozenset({'view'}),
}
NO_SPACE='-'  # about a person or the whole site; `?space=` is refused

R,W='GET','POST PUT PATCH DELETE'
_RULES=[
    # ---- own account and user management: a leaked token must not be able to escalate
    (R,r'auth/me',()),
    (R,r'auth/me/(sessions|tokens|tokens/scopes|events|identities|deletion)',(SESSION,)),
    (W,r'auth/(logout|me)(/.*)?',(SESSION,)),
    (R+' '+W,r'auth/(users|events|signup)(/.*)?',('admin',SESSION)),
    # ---- household spaces; roles inside a space are checked in core/spaces_router.py
    (R,r'spaces',()),
    (R,r'spaces/.+',('ledger:read',SESSION)),
    ('POST',r'spaces',('ledger:write',SESSION)),
    (W,r'spaces/.+',('ledger:read',SESSION)),
    # ---- everyone's own Telegram bot; a token must not be able to redirect someone's messages
    (R+' '+W,r'me/telegram(/.*)?',(SESSION,)),
    (R+' '+W,r'system/telegram(/.*)?',('admin',SESSION)),
    # ---- shell; job rows are filtered by kind in the handlers
    (R,r'system|health/ready|history/policy|jobs(/[^/]+)?|events|ai/quota',()),
    (R,r'wealth/tools',(),NO_SPACE),
    (W,r'jobs/[^/]+/(retry|cancel)',()),
    # ---- what the models are told, and the flows of the daily research
    (R+' '+W,r'prompts(/.*)?',('admin',)),
    (R,r'research-runs(/.*)?',('admin',)),
    (R+' '+W,r'research-(flows|roles|trials)(/.*)?',('admin',)),
    # ---- ledger
    (R+' '+W,r'ledger/(settings|embedding/status|embeddings/rebuild)',('admin',),NO_SPACE),
    (W,r'ledger/webhook-keys(/[^/]+)?',('ledger:write',SESSION),NO_SPACE),
    (R,r'ledger/webhook-keys',('ledger:read',),NO_SPACE),
    (R,r'ledger/(accounts|categories|transactions|review|summary|imports(/[^/]+)?|memory|balances|settlements)',('ledger:read',),'view'),
    ('POST',r'ledger/(transactions|receipts)',('ledger:write',),'add'),
    ('POST',r'ledger/statements(/[^/]+/password)?',('ledger:write',),'manage'),   # only read; what is confirmed goes to ledger/imports
    (R,r'ledger/(receipts|statements)/[^/]+',('ledger:read',),'view'),   # what was read from a picture one sent
    ('POST',r'ledger/settlements',('ledger:write',),'add'),
    ('DELETE',r'ledger/settlements/[^/]+',('ledger:write',),'edit_own'),
    ('PUT',r'ledger/transactions/[^/]+/split',('ledger:write',),'edit_own'),
    ('POST DELETE',r'ledger/transactions/[^/]+/share',('ledger:write',),'own'),   # from one's personal ledger; the household is checked in the handler
    ('PATCH DELETE',r'ledger/transactions/[^/]+',('ledger:write',),'edit_own'),
    ('POST',r'ledger/(transactions/[^/]+/classify|review/confirm-suggestions)',('ledger:write',),'edit_own'),
    ('POST',r'ledger/classify-pending',('ledger:write',),'edit_any'),
    ('PUT',r'ledger/accounts/[^/]+/grants',('ledger:write',SESSION),'own'),   # lets somebody look into an account
    ('PUT',r'ledger/accounts/[^/]+/statement-password',('ledger:write',SESSION),'manage'),
    ('PUT',r'ledger/accounts/[^/]+/my-share',('ledger:write',),'view'),   # only changes the caller's own net worth
    (W,r'ledger/(accounts|categories|imports|memory)(/[^/]+)?',('ledger:write',),'manage'),
    (R,r'ledger/.+',('ledger:read',)),
    (W,r'ledger/.+',('ledger:write',)),
    # ---- reminders of the caller; never about a shared ledger
    (R,r'reminders',('ledger:read',)),
    (W,r'reminders(/.+)?',('ledger:write',)),
    # ---- wealth; the advisor and what-if read spending as well as net worth
    (W,r'wealth/ask',('ai:use','wealth:read','ledger:read'),'view'),
    (R,r'wealth/what-if',('wealth:read','ledger:read'),'view'),
    (R,r'wealth/questions(/[^/]+)?',('wealth:read','ledger:read'),NO_SPACE),
    (R,r'wealth/affordability',('research:read',),NO_SPACE),
    (R,r'wealth/(overview|holdings)',('wealth:read',),'view'),
    (W,r'wealth/(snapshots|holdings(/[^/]+)?)',('wealth:write',),'manage'),
    # ---- research
    (W,r'market/rag/ask',('ai:use','research:read')),
    (R,r'market/(rag/(search|stats)|quotes/[^/]+|industries|flows|index)',('research:read',)),
    (R,r'dashboard|instruments(/[^/]+/(research|flows))?|screeners|preopen-context|monitor|notes|reports(/[^/]+/chart\.png)?',('research:read',)),
    (R,r'(strategies|strategy-drafts|strategy-scorecard|strategy-signals|screening-runs|backtests|paper/accounts)(/.*)?',('research:read',)),
    (W,r'strategy-drafts',('ai:use','research:write')),
    (W,r'reports/[^/]+/send',('research:write',)),
    (W,r'instruments/[^/]+/(watch|history)|watchlist/order|strategies(/.*)?|backtests|paper/.+|alert-rules(/[^/]+)?|monitor/quotes|notes',('research:write',)),
]
RULES=[(frozenset(methods.split()),re.compile('^/api/v1/(?:'+pattern+')$'),needs,*(more or [None])) for methods,pattern,needs,*more in _RULES]


def _rule(method,path):
    method='GET' if method in ('GET','HEAD','OPTIONS') else method
    return next((rule for rule in RULES if method in rule[0] and rule[1].match(path)),None)


def rule_for(method,path):
    """The scopes a route needs, or None when it is not classified."""
    rule=_rule(method,path);return rule[2] if rule else None


def capability(method,path):
    """What the caller must be able to do in the space, or None when the route is not about a space."""
    if not path.startswith(('/api/v1/ledger/','/api/v1/wealth/')):return None
    rule=_rule(method,path);named=rule[3] if rule else None
    return None if named==NO_SPACE else named or 'own'


def required(method,path):
    needs=rule_for(method,path)
    return ('admin',) if needs is None else needs


def granted(role,disabled=()):
    """What a person may do: their role, minus the modules switched off for them."""
    return ROLE_SCOPES.get(role,frozenset())-frozenset(disabled or ())


def switched_off(scopes):
    """Validate users.disabled_scopes; a module that cannot be read cannot be changed either."""
    allowed=[s for s in SCOPES if s!='admin']   # administration is a role, not a module
    unknown=[s for s in scopes if s not in allowed]
    if unknown:raise ValueError('不能關閉的權限：'+'、'.join(unknown))
    chosen=set(scopes)|{s.replace(':read',':write') for s in scopes if s.endswith(':read')}
    return [s for s in allowed if s in chosen]


def refusal(principal,needs,reading):
    """Why this caller was refused, in words the person can act on."""
    missing=[s for s in needs if not principal.has(s)]
    if principal.via=='token':
        if SESSION in missing:return '存取權杖不能用於帳號與金鑰管理，請用瀏覽器登入'
        return '此存取權杖缺少權限：'+'、'.join(missing)
    if 'admin' in missing:return '僅管理員可查看' if reading else '僅管理員可變更系統設定'
    off=[s for s in missing if s in principal.disabled]
    if off:return '系統管理員沒有為你的帳號開放'+('修改' if off[0].endswith(':write') and principal.has(off[0].replace(':write',':read')) else '')+'「'+MODULES[off[0].split(':')[0]]+'」'
    return '你的帳號只能查看，不能新增或修改'


def normalize(scopes,held):
    """Validate scopes for a new token against what its owner holds; ':write' implies ':read' so tokens are usable."""
    unknown=[s for s in scopes if s not in SCOPES]
    if unknown:raise ValueError('不支援的權限：'+'、'.join(unknown))
    chosen=set(scopes)|{s.replace(':write',':read') for s in scopes if s.endswith(':write')}
    if not chosen:raise ValueError('請至少選擇一項權限')
    beyond=chosen-held
    if beyond:raise ValueError('你的帳號沒有這些權限：'+'、'.join(sorted(beyond)))
    return [s for s in SCOPES if s in chosen]


# ---------- background jobs ----------

def job_module(kind):
    if kind.startswith(('ledger_','reminder_')) or kind=='fx_sync':return 'ledger'
    if kind in ('wealth_ask','net_worth_snapshot','budget_alert'):return 'wealth'
    return 'research'


JOB_KINDS={'ledger':('ledger_classify','ledger_embed_memory','fx_sync','reminder_send','reminder_read','ledger_receipt_read','ledger_statement_read'),'wealth':('wealth_ask','net_worth_snapshot','budget_alert')}


def hidden_job_kinds(principal):
    """Job kinds whose payload or result belongs to a module this caller cannot read."""
    return [k for module,kinds in JOB_KINDS.items() if not principal.has(module+':read') for k in kinds]
