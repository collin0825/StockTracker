"""A photographed receipt for the entry window. Only reads: recording is the ordinary POST /ledger/transactions."""
from datetime import date
from fastapi import APIRouter,Depends,HTTPException,Request
from ...core.spaces import current_space
from ...db import get_db,now
from ..reminders import reader
from ..reminders.service import TZ
from . import desk,pictures,receipt

router=APIRouter(prefix='/api/v1/ledger',tags=['ledger'])


async def picture(request:Request):
    if request.headers.get('content-type','').split(';')[0].strip().lower() not in pictures.FORMATS:raise HTTPException(415,'只能讀照片（JPEG、PNG、WebP）')
    data=bytearray()
    async for part in request.stream():
        data+=part
        if len(data)>pictures.MAX_BYTES:raise HTTPException(413,f'照片太大，請傳 {pictures.MAX_BYTES//1_000_000} MB 以內的照片')
    return bytes(data)


@router.post('/receipts')
def receipt_read(space=Depends(current_space),data:bytes=Depends(picture),db=Depends(get_db)):   # in this order: nothing is taken from somebody who may not
    """An electronic invoice is answered at once; anything else with a number to ask for the answer of the model."""
    if not data:raise ValueError('沒有收到照片')
    found=receipt.scanned(data)
    if found:return {'state':'done','receipt':receipt.completed(db,space,found)}
    if not reader.available(db):raise ValueError(receipt.no_model())
    today:date=now().astimezone(TZ).date();db.rollback()   # nothing of the database is held while a model reads
    return {'state':'reading','id':desk.start(space.user_id,lambda:receipt.understood(data,today))}


@router.get('/receipts/{number}')
def receipt_result(number:str,space=Depends(current_space),db=Depends(get_db)):
    ticket=desk.look(space.user_id,number)
    if not ticket:raise HTTPException(404,'讀取中斷了，請再拍一次')
    if ticket['state']=='failed':raise ValueError(ticket['error'])
    return {'state':'done','receipt':receipt.completed(db,space,ticket['result'])} if ticket['state']=='done' else {'state':'reading'}
