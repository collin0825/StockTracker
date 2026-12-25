"""A statement as PDF or photo for the import page. Only reads: what is confirmed goes to POST /ledger/imports.

The file is held in this process while it is read. One with a password waits here, for ten minutes at most, until the
password was typed; the password comes in the body of a request of its own, never in an address.
"""
from fastapi import APIRouter,Depends,HTTPException,Request
from pydantic import Field,SecretStr
from ...core.spaces import current_space
from ...db import get_db,now
from ..ledger.router import Strict,changeable_account
from ..reminders import reader
from ..reminders.service import today
from ..scan import desk,pictures
from . import filing,passwords,pdf,reading

router=APIRouter(prefix='/api/v1/ledger',tags=['ledger'])
GONE='讀取中斷了，請再選一次檔案'


async def sent(request:Request):
    if request.headers.get('content-type','').split(';')[0].strip().lower() not in pictures.FORMATS|{'application/pdf'}:raise HTTPException(415,'只能讀 PDF 或照片（JPEG、PNG、WebP）')
    data=bytearray()
    async for part in request.stream():   # in memory: a form with a file would be written to a temporary one
        data+=part
        if len(data)>pdf.MAX_BYTES:raise HTTPException(413,f'檔案太大，請傳 {pdf.MAX_BYTES//1_000_000} MB 以內的檔案')
    return bytes(data)


def begin(db,space,data,typed=None):
    known=([(None,typed)] if typed else [])+passwords.known(db,filing.cards(db,space));available=reader.available(db);day=today(now());db.rollback()   # nothing of the database is held while it is read
    def work(tell):
        try:x,used=reading.read(data,day,[p for _,p in known],available,lambda part,parts:tell(part=part,parts=parts))
        except pdf.Locked:return {'locked':data,'wrong':bool(typed)}
        return {'statement':x,'opened':known[used][0] if used>=0 else None}
    return {'state':'reading','id':desk.start(space.user_id,work,tells=True)}


@router.post('/statements')
def statement_read(space=Depends(current_space),data:bytes=Depends(sent),db=Depends(get_db)):   # in this order: nothing is taken from somebody who may not
    if not data:raise ValueError('沒有收到檔案')
    return begin(db,space,data)


@router.get('/statements/{number}')
def statement_result(number:str,space=Depends(current_space),db=Depends(get_db)):
    """{state: reading | locked | done, …}"""
    ticket=desk.look(space.user_id,number)
    if not ticket:raise HTTPException(404,GONE)
    if ticket['state']=='failed':raise ValueError(ticket['error'])
    if ticket['state']=='reading':return {'state':'reading','part':ticket.get('part'),'parts':ticket.get('parts')}
    result=ticket['result']
    if 'locked' in result:return {'state':'locked','wrong':result['wrong']}
    account=filing.card_of(filing.cards(db,space),result['statement'],result['opened']);return {'state':'done','statement':result['statement'],'account_id':account and account.id}


class PasswordInput(Strict):
    password:SecretStr=Field(min_length=1,max_length=100)


@router.post('/statements/{number}/password')
def statement_password(number:str,data:PasswordInput,space=Depends(current_space),db=Depends(get_db)):
    ticket=desk.look(space.user_id,number);result=(ticket or {}).get('result') or {}
    if 'locked' not in result:raise HTTPException(404,GONE)
    desk.take(space.user_id,number);return begin(db,space,result['locked'],data.password.get_secret_value())


class KeptPassword(Strict):
    password:SecretStr=Field(max_length=100)   # empty: forget it


@router.put('/accounts/{aid}/statement-password')
def keep_password(aid:str,data:KeptPassword,space=Depends(current_space),db=Depends(get_db)):
    account=changeable_account(db,space,aid)
    if account.kind!='credit_card':raise ValueError('只有信用卡帳戶可以存帳單密碼')
    passwords.save(db,account,data.password.get_secret_value().strip());db.commit();return {'stored':bool(data.password.get_secret_value().strip())}
