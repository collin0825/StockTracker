"""Administrators connect external MCP servers and choose which of their tools the advisor may call."""
import re
from datetime import timedelta
from fastapi import APIRouter,Depends,HTTPException
from pydantic import BaseModel,ConfigDict,Field
from sqlalchemy import select,func
from ...core.auth import require_admin
from ...core.models import McpServer,McpCall
from ...credentials import seal
from ...data import json_value,public
from ...db import get_db,now
from . import client

router=APIRouter(prefix='/api/v1/mcp-servers',tags=['external-mcp'],dependencies=[Depends(require_admin)])


class Strict(BaseModel):model_config=ConfigDict(extra='forbid')


class ServerInput(Strict):
    name:str=Field(min_length=1,max_length=80)
    url:str=Field(min_length=8,max_length=500)
    auth_header:str=Field('',max_length=60,pattern=r'^[A-Za-z0-9-]*$')
    secret:str=Field('',max_length=2000)
    clear_secret:bool=False
    enabled:bool=False
    members_allowed:bool=False
    daily_calls:int=Field(100,ge=1,le=5000)


class ToolChoice(Strict):enabled:list[str]=Field(max_length=client.MAX_TOOLS)


class TryInput(Strict):
    tool:str=Field(max_length=128)
    arguments_json:str=Field('{}',max_length=1000)


def view(db,row):
    data={k:v for k,v in public(row).items() if k!='encrypted_secret'}
    used=db.scalar(select(func.count()).select_from(McpCall).where(McpCall.server_id==row.id,McpCall.created_at>=now()-timedelta(days=1)))
    return json_value({**data,'secret_configured':bool(row.encrypted_secret),'calls_24h':used})


def find(db,sid):
    row=db.get(McpServer,sid)
    if not row:raise HTTPException(404,'找不到 MCP 伺服器')
    return row


def new_slug(db,name):
    base=re.sub(r'[^a-z0-9]+','-',name.lower()).strip('-')[:18] or 'server'
    taken=set(db.scalars(select(McpServer.slug)));n=1;slug=base
    while slug in taken:n+=1;slug=f'{base}-{n}'
    return slug


def apply(db,row,data):
    url=client.validate_url(data.url)
    # A key belongs to the server it was entered for: never send it to a different address.
    if row.encrypted_secret and url!=row.url and not data.secret:row.encrypted_secret=''
    if url!=row.url:row.tools=[];row.server_info={}
    row.name=data.name.strip();row.url=url;row.auth_header=data.auth_header;row.enabled=data.enabled;row.members_allowed=data.members_allowed;row.daily_calls=data.daily_calls;row.updated_at=now()
    if data.clear_secret:row.encrypted_secret=''
    if data.secret.strip():row.encrypted_secret=seal(data.secret.strip())


@router.get('')
def servers(db=Depends(get_db)):return [view(db,x) for x in db.scalars(select(McpServer).order_by(McpServer.created_at))]


@router.post('',status_code=201)
def create(data:ServerInput,db=Depends(get_db)):
    row=McpServer(slug=new_slug(db,data.name),name='',url='',tools=[],server_info={},encrypted_secret='',last_error='')
    apply(db,row,data);db.add(row);client.discover(row);db.commit();return view(db,row)


@router.put('/{sid}')
def update(sid:str,data:ServerInput,db=Depends(get_db)):
    row=find(db,sid);apply(db,row,data);db.commit();return view(db,row)


@router.delete('/{sid}')
def remove(sid:str,db=Depends(get_db)):
    db.delete(find(db,sid));db.commit();return {'id':sid,'deleted':True}


@router.post('/{sid}/discover')
def discover(sid:str,db=Depends(get_db)):
    row=find(db,sid);client.discover(row);db.commit();return view(db,row)


@router.put('/{sid}/tools')
def choose(sid:str,data:ToolChoice,db=Depends(get_db)):
    row=find(db,sid);wanted=set(data.enabled);known={t['name'] for t in row.tools}
    if wanted-known:raise ValueError('找不到工具：'+'、'.join(sorted(wanted-known))[:200])
    others=sum(bool(t.get('enabled')) for s in db.scalars(select(McpServer).where(McpServer.id!=sid)) for t in s.tools)
    if others+len(wanted)>client.MAX_ENABLED:raise ValueError(f'最多同時啟用 {client.MAX_ENABLED} 個外部工具，太多會讓模型選錯')
    row.tools=[{**t,'enabled':t['name'] in wanted,'changed':False} for t in row.tools];row.updated_at=now();db.commit();return view(db,row)


@router.post('/{sid}/call')
def try_tool(sid:str,data:TryInput,user=Depends(require_admin),db=Depends(get_db)):
    row=find(db,sid);tool=next((t for t in row.tools if t['name']==data.tool),None)
    if not tool:raise HTTPException(404,'找不到工具')
    arguments=client.parse_arguments(tool,data.arguments_json);db.commit()  # release the row before the network call
    return {'text':client.call(sid,data.tool,arguments,user.id)}


@router.get('/{sid}/calls')
def calls(sid:str,db=Depends(get_db)):
    find(db,sid)
    return json_value([public(x) for x in db.scalars(select(McpCall).where(McpCall.server_id==sid).order_by(McpCall.created_at.desc()).limit(50))])
