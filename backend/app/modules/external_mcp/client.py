"""Client side of the Model Context Protocol: this app calls tools on *other people's* servers.

Everything a remote server sends is untrusted input:
* Only Streamable HTTP over HTTPS to public hosts (private hosts need MCP_EXTRA_HOSTS); no redirects,
  no compressed or oversized bodies, one overall time limit.
* Nothing is callable until an administrator enables that tool, and a tool whose description or
  parameters change is switched off again until it is reviewed.
* Local `command`/stdio servers are not supported: they would run third-party code inside this app.
"""
import hashlib
import json
import ssl
import time
from datetime import timedelta
import anyio
import httpx
import jsonschema
import truststore
from mcp import ClientSession,types
from mcp.client.streamable_http import streamable_http_client
from mcp.shared.exceptions import McpError
from referencing import Registry
from sqlalchemy import select,func
from ...config import settings
from ...connectors import validate_source_url
from ...core.models import McpServer,McpCall,User
from ...credentials import unseal
from ...db import now,transaction

TIMEOUT_SECONDS=25
MAX_BYTES=2_000_000
MAX_TOOLS=200
MAX_ENABLED=15
MAX_TEXT=2500
PREFIX='ext:'


def extra_hosts():return {x.strip() for x in settings().mcp_extra_hosts.split(',') if x.strip()}


def validate_url(url,resolve=False):
    url=validate_source_url(url.strip(),resolve,extra=extra_hosts(),setting='MCP_EXTRA_HOSTS',what='MCP 伺服器')
    if httpx.URL(url).scheme!='https' and httpx.URL(url).host not in extra_hosts():raise ValueError('公開的 MCP 伺服器必須使用 HTTPS')
    return url

# ---------- transport ----------


class _Capped(httpx.AsyncByteStream):
    def __init__(self,inner,abort):self.inner=inner;self.abort=abort

    async def __aiter__(self):
        size=0
        async for chunk in self.inner:
            size+=len(chunk)
            if size>MAX_BYTES:self.abort(ValueError('回應超過大小上限'));return
            yield chunk

    async def aclose(self):await self.inner.aclose()


class _Transport(httpx.AsyncBaseTransport):
    """Enforces the limits. The SDK logs a failed request and keeps waiting for an answer that will never
    come, so `abort(exc)` ends the whole attempt at once with the real reason."""
    def __init__(self,inner,abort):self.inner=inner;self.abort=abort

    async def handle_async_request(self,request):
        required=request.method=='POST'  # the GET stream for server notices is optional
        try:response=await self.inner.handle_async_request(request)
        except httpx.RequestError as exc:
            if required:self.abort(exc)
            raise
        if required and response.status_code>=400:self.abort(httpx.HTTPStatusError('',request=request,response=httpx.Response(response.status_code)))
        if response.headers.get('content-encoding','identity')!='identity':self.abort(ValueError('不接受壓縮回應'))
        return httpx.Response(response.status_code,headers=response.headers,stream=_Capped(response.stream,self.abort),extensions=response.extensions,request=request)

    async def aclose(self):await self.inner.aclose()


def make_transport():return httpx.AsyncHTTPTransport(verify=truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT))


def explain(exc,secret=''):
    """A short reason that is safe to store and show."""
    while isinstance(exc,BaseExceptionGroup) and exc.exceptions:exc=exc.exceptions[0]
    if isinstance(exc,httpx.HTTPStatusError):
        code=exc.response.status_code
        text='伺服器要求授權，或金鑰無效' if code in (401,403) else '呼叫次數已達對方上限，請稍後再試' if code==429 else f'伺服器回應 HTTP {code}'
    elif isinstance(exc,(httpx.TimeoutException,TimeoutError)):text='連線逾時'
    elif isinstance(exc,httpx.RequestError):text='無法連線'
    elif isinstance(exc,McpError):text='伺服器回報錯誤：'+str(exc)
    elif isinstance(exc,ValueError):text=str(exc)
    else:text='連線未完成：'+type(exc).__name__
    return (text.replace(secret,'***') if secret else text)[:300]


def _run(url,header,secret,work):
    """Open one session, run `work(session)` and close it. Raises ValueError with a safe message."""
    validate_url(url,resolve=True)
    headers={'User-Agent':'wealth-os-mcp-client/0.2','Accept-Encoding':'identity'}
    if secret:headers[header or 'Authorization']=secret if header and header.lower()!='authorization' else 'Bearer '+secret
    failure=[]
    async def main():
        with anyio.fail_after(TIMEOUT_SECONDS) as scope:
            def abort(exc):failure.append(exc);scope.cancel()
            async with httpx.AsyncClient(transport=_Transport(make_transport(),abort),timeout=TIMEOUT_SECONDS,headers=headers,follow_redirects=False) as http:
                async with streamable_http_client(url,http_client=http) as (read,write,_):
                    async with ClientSession(read,write,read_timeout_seconds=timedelta(seconds=TIMEOUT_SECONDS-3),client_info=types.Implementation(name='wealth-os',version='0.2.0')) as session:
                        info=await session.initialize()
                        return info,await work(session)
    try:
        done=anyio.run(main)
        if done is None:raise failure[0] if failure else TimeoutError()
        return done
    except Exception as exc:raise ValueError('外部 MCP：'+explain(failure[0] if failure else exc,secret)) from None

# ---------- tools ----------


def fingerprint(tool):
    return hashlib.sha256(json.dumps([tool['name'],tool['description'],tool['schema'],tool['read_only']],sort_keys=True,ensure_ascii=False).encode()).hexdigest()


def fetch_tools(url,header='',secret=''):
    async def work(session):
        found=[];cursor=None
        for _ in range(10):
            page=await session.list_tools(params=types.PaginatedRequestParams(cursor=cursor) if cursor else None)
            found+=page.tools;cursor=page.nextCursor
            if not cursor or len(found)>=MAX_TOOLS:break
        return found[:MAX_TOOLS]
    info,tools=_run(url,header,secret,work)
    rows=[]
    for t in tools:
        row={'name':t.name[:128],'title':(t.title or '')[:120],'description':(t.description or '')[:2000],'schema':t.inputSchema or {},'read_only':bool(t.annotations and t.annotations.readOnlyHint)}
        rows.append({**row,'hash':fingerprint(row)})
    return {'name':info.serverInfo.name[:120],'version':(info.serverInfo.version or '')[:40],'protocol':str(info.protocolVersion)},rows


def merge(old,new):
    """Keep an administrator's choice only while the tool is exactly what they approved."""
    before={t['name']:t for t in old};rows=[]
    for tool in new:
        was=before.get(tool['name']);same=was and was['hash']==tool['hash']
        rows.append({**tool,'enabled':bool(same and was.get('enabled')),'changed':bool(was and (was.get('changed') if same else was.get('enabled') or was.get('changed')))})
    return rows


def secret_of(server):return unseal(server.encrypted_secret) if server.encrypted_secret else ''


def discover(server):
    """Connect and refresh the tool list; the error is stored on the row, so check `last_error`."""
    server.last_check_at=now()
    try:
        info,tools=fetch_tools(server.url,server.auth_header,secret_of(server))
        server.server_info=info;server.tools=merge(server.tools or [],tools);server.last_error=''
    except ValueError as exc:server.last_error=str(exc)[:500]
    return server


def slim(schema):
    """Only what a planner needs to fill in the arguments."""
    properties={}
    for name,spec in list((schema.get('properties') or {}).items())[:12]:
        if not isinstance(spec,dict):continue
        properties[str(name)[:60]]={k:(str(v)[:120] if k=='description' else v) for k,v in spec.items() if k in ('type','description','enum','default','format') and len(json.dumps(v,default=str))<300}
    return {'properties':properties,'required':[str(x)[:60] for x in (schema.get('required') or [])][:12]}


def available(db,user_id):
    """{'ext:<server>:<tool>': (server id, server name, tool)} this person may use."""
    user=db.get(User,user_id) if user_id else None
    if not user:return {}
    q=select(McpServer).where(McpServer.enabled.is_(True)).order_by(McpServer.slug)
    if user.role!='admin':q=q.where(McpServer.members_allowed.is_(True))
    return {f'{PREFIX}{s.slug}:{t["name"]}':(s.id,s.name,t) for s in db.scalars(q) for t in s.tools if t.get('enabled')}


def plan_items(tools):
    return [{'id':key,'name':key,'description':f'外部服務「{server}」：'+((t['title']+'。') if t['title'] else '')+t['description'][:300],'parameters':slim(t['schema'])} for key,(_,server,t) in tools.items()]


def parse_arguments(tool,raw):
    if len(raw or '')>1000:raise ValueError('參數過長')
    try:value=json.loads(raw or '{}')
    except ValueError:raise ValueError('參數不是有效的 JSON') from None
    if not isinstance(value,dict):raise ValueError('參數必須是 JSON 物件')
    value={k:v for k,v in value.items() if v is not None}
    try:jsonschema.Draft202012Validator(tool['schema'],registry=Registry()).validate(value)  # an empty registry never fetches remote $refs
    except jsonschema.ValidationError as exc:raise ValueError('參數不符合工具規格：'+'.'.join(map(str,exc.absolute_path))[:60]+' '+exc.validator) from None
    except Exception:raise ValueError('工具的參數規格無法驗證') from None
    return value


def text_of(result):
    parts=[c.text for c in result.content if isinstance(c,types.TextContent)]
    text='\n'.join(parts).strip() or (json.dumps(result.structuredContent,ensure_ascii=False) if result.structuredContent else '')
    return text[:MAX_TEXT]+('…（已截斷）' if len(text)>MAX_TEXT else '')


def call(server_id,tool_name,arguments,user_id=None):
    """Run one enabled tool. Limits and the audit row use their own transactions, so they survive a failure."""
    from ...core.metrics import MCP_CALLS
    with transaction() as db:
        server=db.scalar(select(McpServer).where(McpServer.id==server_id).with_for_update())
        if not server or not server.enabled:raise ValueError('外部 MCP 伺服器未啟用')
        tool=next((t for t in server.tools if t['name']==tool_name and t.get('enabled')),None)
        if not tool:raise ValueError('此工具尚未由系統管理員啟用')
        used=db.scalar(select(func.count()).select_from(McpCall).where(McpCall.server_id==server_id,McpCall.created_at>=now()-timedelta(days=1)))
        if used>=server.daily_calls:raise ValueError('已達此 MCP 伺服器的 24 小時呼叫上限')
        row=McpCall(server_id=server_id,user_id=user_id,tool=tool_name,error='未完成');db.add(row);db.flush()
        cid,slug,url,header,secret=row.id,server.slug,server.url,server.auth_header,secret_of(server)
    started=time.monotonic();error=''
    async def work(session):
        # Not session.call_tool: that validates against the server's own output schema, which may point anywhere.
        return await session.send_request(types.ClientRequest(types.CallToolRequest(params=types.CallToolRequestParams(name=tool_name,arguments=arguments))),types.CallToolResult)
    try:
        _,result=_run(url,header,secret,work);text=text_of(result)
        if result.isError:raise ValueError('外部 MCP 工具回報錯誤：'+text[:200])
        return text
    except ValueError as exc:error=str(exc)[:300];raise
    finally:
        MCP_CALLS.labels(slug,'failed' if error else 'ok').inc()
        with transaction() as db:
            row=db.get(McpCall,cid)
            if row:row.ok=not error;row.error=error;row.duration_ms=int((time.monotonic()-started)*1000)
