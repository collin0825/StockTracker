from typing import Literal
from fastapi import APIRouter,Depends
from ...data import json_value
from ...db import get_db
from . import service

router=APIRouter(prefix='/api/v1',tags=['flows'])


@router.get('/market/flows')
def market(who:Literal['total','foreign','trust']='total',db=Depends(get_db)):return json_value(service.market(db,who))


@router.get('/instruments/{iid}/flows')
def stock(iid:str,db=Depends(get_db)):return json_value(service.stock(db,iid))
