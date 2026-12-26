"""Which text a prompt has now, and its versions: draft → in use → old.

The version of one flow comes before the one for all flows, and that one before the default. A draft can be put to
use only with the text that passed a trial (trial.py), unless the administrator confirms that they want it anyway.
"""
import re
from fastapi import HTTPException
from sqlalchemy import func,select,text as sql
from ...db import now
from ...models import WorkflowEvent
from .catalogue import MADE,MAX_TEXT,compose,default_text,entry as entry_of,fingerprint
from .models import PromptVersion

MIN_TEXT=10
CONSEQUENCE={'digest':'模型的整理如果被檢查擋下，報告會沒有「新聞重點」，改列新聞標題。','report':'模型的研判如果被檢查擋下，報告會改用規則版，沒有「AI 綜合研判」。',
    'strategy':'模型的草稿如果被檢查擋下，會改用規則範本。','classify':'模型的分類如果被檢查擋下，交易會進待審核。',
    'answer':'模型的回答如果被檢查擋下，顧問會回覆沒有完成。','filings':'模型的回答如果被檢查擋下，提問會顯示失敗。'}
ROLE='這個角色的結果如果被檢查擋下，彙整會寫「缺少這個角色的結果」，其他步驟照常。'


class Prompt(str):
    """What the model is told, and `ref`: which version of which prompt that is, for the records of its use."""
    ref:dict

    def __new__(cls,text,ref):
        self=super().__new__(cls,text);self.ref=ref;return self


def built(entry,row=None,scope=''):
    return Prompt(compose(entry,row.text if row else None,scope=scope),{'id':entry.id,'version':row.version if row else 0,'scope':row.scope if row else scope})


def in_use(db,pid,flow=None):
    """The version that applies, or None for the default."""
    rows={x.scope:x for x in db.scalars(select(PromptVersion).where(PromptVersion.prompt==pid,PromptVersion.status=='active',PromptVersion.scope.in_({'',flow or ''})))}
    if flow and rows.get(flow):return rows[flow]
    if flow and default_text(entry_of(db,pid),flow)!=entry_of(db,pid).text:return None
    return rows.get('')


def pending(db,pid,flow):
    """The draft that would change what this flow asks, or None. One for all flows changes nothing where a flow has its own."""
    has_own=bool(flow and (one(db,pid,flow,'active') or default_text(entry_of(db,pid),flow)!=entry_of(db,pid).text))
    return one(db,pid,flow,'draft') or (None if has_own else one(db,pid,'','draft'))


def begun(db,pid,flow=''):
    """Whether there is a text to work with. The one a new role is made with is a draft like any other."""
    return not pid.startswith(MADE) or in_use(db,pid,flow) is not None


def chosen(db,pid,flow=None):
    e=entry_of(db,pid);row=in_use(db,pid,flow)
    scope=flow if (not row and flow and default_text(e,flow)!=e.text) else ''
    return built(e,row,scope=scope)


def at_start(db,pid,payload):
    """For a step of a run: the version that was in use when the run began, if the run says which."""
    if 'prompt_version' not in payload:return chosen(db,pid,payload.get('event_id'))
    e=entry_of(db,pid);row=db.get(PromptVersion,payload['prompt_version']) if payload['prompt_version'] else None
    flow=payload.get('event_id') or ''
    scope=flow if (not row and flow and default_text(e,flow)!=e.text) else ''
    return built(e,row,scope=scope)


def with_rules(prompt,rules):
    """The same prompt with more fixed rules behind it, for what only this question needs."""
    return Prompt(prompt+rules,prompt.ref)


def editable(db,pid):
    entry=entry_of(db,pid)
    if entry.locked:raise HTTPException(409,'這個 prompt 只能看：'+entry.locked)
    return entry


def typed(value):
    """What somebody typed, without characters that cannot be shown or stored."""
    value=re.sub(r'[ \t]+\n','\n',value.replace('\r\n','\n').replace('\r','\n')).strip()
    if any((ord(c)<32 and c not in '\n\t') or ord(c)==127 or 0xd800<=ord(c)<0xe000 for c in value):raise ValueError('文字裡有無法顯示的控制字元，請重新輸入')
    return value


def cleaned(value):
    value=typed(value)
    if len(value)<MIN_TEXT:raise ValueError(f'至少要寫 {MIN_TEXT} 個字；想用原本的文字請按「恢復預設」')
    if len(value)>MAX_TEXT:raise ValueError(f'最多 {MAX_TEXT} 個字，目前 {len(value)} 個字；太長會擠掉要給模型看的資料')
    return value


def _locked(db,pid,scope):
    """One change at a time to the versions of a prompt."""
    db.execute(sql('SELECT pg_advisory_xact_lock(hashtext(:k))'),{'k':f'prompt:{pid}:{scope}'})


def one(db,pid,scope,status):
    return db.scalar(select(PromptVersion).where(PromptVersion.prompt==pid,PromptVersion.scope==scope,PromptVersion.status==status))


def check_scope(db,entry,scope):
    if scope and not entry.flows:raise ValueError('這個 prompt 沒有流程，只有一份')
    if scope and not db.get(WorkflowEvent,scope):raise HTTPException(404,'找不到這個流程')


def save_draft(db,pid,scope,text,note,user_id):
    """(the draft, whether it is a new one)"""
    entry=editable(db,pid);check_scope(db,entry,scope);text=cleaned(text);_locked(db,pid,scope)
    used=in_use(db,pid,scope)
    if (used or not pid.startswith(MADE)) and text==cleaned(used.text if used else default_text(entry,scope)):raise ValueError('文字和使用中的相同，沒有需要儲存的草稿')
    row=one(db,pid,scope,'draft');new=not row
    if new:
        last=db.scalar(select(func.max(PromptVersion.version)).where(PromptVersion.prompt==pid,PromptVersion.scope==scope))
        row=PromptVersion(prompt=pid,scope=scope,version=(last or 0)+1,created_by=user_id);db.add(row)
    row.text=text;row.note=typed(note);row.updated_at=now()
    if not new:row.created_by=user_id
    db.flush();return row,new


def drop_draft(db,pid,scope):
    editable(db,pid);_locked(db,pid,scope);row=one(db,pid,scope,'draft')
    if not row:raise HTTPException(404,'沒有草稿')
    db.delete(row);db.flush()


def passed(db,row):return row.trial.get('status')=='passed' and row.trial.get('fingerprint')==fingerprint(entry_of(db,row.prompt),row.text)


def activate(db,pid,version_id,user_id,confirm=False):
    """A draft, or a version that was in use before. Returns (row, the version it replaces)."""
    editable(db,pid);row=db.get(PromptVersion,version_id)
    if not row or row.prompt!=pid:raise HTTPException(404,'找不到這個版本')
    _locked(db,pid,row.scope);db.refresh(row)
    if row.status=='active':raise HTTPException(409,'這一版已經在使用')
    if not passed(db,row) and not confirm:
        why='這一版還沒有試跑' if not row.trial else '試跑之後改過文字或固定規則' if row.trial.get('fingerprint')!=fingerprint(entry_of(db,pid),row.text) else '這一版沒有通過試跑'
        raise HTTPException(409,{'message':why+'。'+(ROLE if pid.startswith(MADE) else CONSEQUENCE[pid])+'確定要啟用嗎？','needs_confirm':True})
    before=one(db,pid,row.scope,'active')
    if before:before.status='old';db.flush()   # never two in use, not even for a moment
    row.status='active';row.activated_by=user_id;row.activated_at=now();db.flush()
    return row,before


def restore(db,pid,scope):
    """Back to the default, or for one flow back to what all flows use. Returns the version that was in use."""
    editable(db,pid);_locked(db,pid,scope);row=one(db,pid,scope,'active')
    if not row:raise HTTPException(409,'目前用的就是'+('全部流程共用的文字' if scope else '預設文字'))
    if pid.startswith(MADE) and not (scope and one(db,pid,'','active')):raise HTTPException(409,'共用的版本還沒有啟用過，不能改用它' if scope else '自訂的角色沒有預設文字，可以從歷史版本換回以前的')
    row.status='old';db.flush();return row
