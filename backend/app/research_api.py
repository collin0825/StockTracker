"""Flows, their steps and their runs, for the pages of 「AI 與流程」. Administrators only."""
from fastapi import APIRouter,Depends,HTTPException,Query
from . import research_runs as R
from .core.auth import current_user
from .data import json_value
from .db import get_db

router=APIRouter(prefix='/api/v1',tags=['Research flows'])


@router.get('/research-flows')
def flows(user=Depends(current_user),db=Depends(get_db)):return json_value(R.flows(db,user.id))


@router.get('/research-runs')
def runs(flow:str|None=Query(None,max_length=36),limit:int=Query(10,ge=1,le=R.RUNS),user=Depends(current_user),db=Depends(get_db)):return json_value(R.runs(db,user.id,flow,limit))


@router.get('/research-runs/{run_id}')
def run(run_id:str,user=Depends(current_user),db=Depends(get_db)):
    found=R.one_run(db,run_id,user.id)
    if not found:raise HTTPException(404,'找不到這次執行')
    return json_value(found)
