"""Backups with the real programs: made, thinned out, refused, and restored."""
import re
import shutil
import stat
from datetime import date,timedelta
from pathlib import Path
from types import SimpleNamespace
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select,text
from app.config import settings
from app.core import backup
from app.db import OWNER_URL,Session,engine,owner_engine,transaction
from app.main import app
from app.models import AppSetting,Job,Note
from app.modules.jobs import handle

programs=pytest.mark.skipif(not (backup.TOOLS/'pg_dump').exists() or not shutil.which('age'),reason='pg_dump and age are in the image: sh scripts/test.sh')


@pytest.fixture
def place(db,tmp_path,monkeypatch):
    import subprocess
    made=subprocess.run(['age-keygen'],capture_output=True,text=True).stdout.splitlines()[-1]
    monkeypatch.setattr(settings(),'backup_folder',str(tmp_path));monkeypatch.setattr(settings(),'backup_encryption_key',made)
    return tmp_path


def make(manual=False):
    with transaction() as db:return handle(db,SimpleNamespace(kind='database_backup',payload={'manual':manual}))


def test_seven_days_and_four_weeks_stay():
    names=[];start=date(2026,1,1)
    for n in range(120):
        names.append(f'wealth-os-{start+timedelta(days=n):%Y%m%d}-040000-daily.dump.age')
        names=[x for x in names if x not in backup.outdated(names,7,4)]
    days=[date.fromisoformat(re.search(r'\d{8}',x)[0]) for x in names];last=start+timedelta(days=119)
    assert days[-7:]==[last-timedelta(days=6-n) for n in range(7)] and len(days)==11
    assert all(d.weekday()==6 for d in days[:3]) and [b-a for a,b in zip(days[:3],days[1:3])]==[timedelta(days=7)]*2   # Sundays, a week apart


def test_backups_by_hand_do_not_push_out_daily_ones():
    daily=[f'wealth-os-202611{d:02}-040000-daily.dump.age' for d in range(1,8)];manual=[f'wealth-os-20261107-1{n}0000-manual.dump.age' for n in range(6)]
    others=['twstock-before.dump','20261107-040000-before-sha-1234567.dump','notes.txt']
    assert sorted(backup.outdated([*daily,*manual,*others],7,4))==manual[:3]


def test_client_programs_are_as_new_as_the_server():
    root=Path(__file__).resolve().parents[2]
    if not (root/'compose.yaml').exists():pytest.skip('only the backend folder is here')
    image=re.search(r'image: (\S*pgvector\S*)',(root/'compose.yaml').read_text())[1]
    assert f'FROM {image} AS postgres' in (root/'backend/Dockerfile').read_text()


@programs
def test_a_backup_is_private_complete_and_comes_back(db,place):
    db.add(Note(id='kept',user_id='owner',instrument_id='TWSE:2330',content='備份前'));db.commit()
    (place/'.wealth-os-cut-off.partial').write_bytes(b'x');(place/'someone-elses.dump').write_bytes(b'x')
    result=make();path=place/result['name']
    assert sorted(p.name for p in place.iterdir())==sorted([path.name,'someone-elses.dump']) and stat.S_IMODE(path.stat().st_mode)==0o600
    assert path.read_bytes().startswith(b'age-encryption.org/v1') and '備份前'.encode() not in path.read_bytes() and result['rows']>50 and '已確認可以讀取' in result['message']
    found,wrong=backup.rehearse(path);assert wrong==[] and found['public.research_notes']==1 and 'ledger.transactions' in found
    # Something is lost afterwards, and the whole database is put back; the present one is kept aside.
    db.execute(text('delete from research_notes'));db.commit()
    with pytest.raises(ValueError,match='連線在使用資料庫'):backup.restore(path)
    db.close();engine.dispose();rows,aside=backup.restore(path)
    try:
        with Session(bind=owner_engine) as fresh:assert fresh.get(Note,'kept') and fresh.scalar(text('select current_database()'))==OWNER_URL.database
        assert rows['public.research_notes']==1
        with backup.server().connect() as s:left=[x for x, in s.execute(text("select datname from pg_database")) if x.startswith(OWNER_URL.database+'_')]
        assert left==[aside]
    finally:backup.remove(aside)


@programs
def test_a_failed_backup_leaves_the_old_ones(db,place,monkeypatch):
    first=make()['name']
    monkeypatch.setattr(backup,'check',lambda path:(_ for _ in ()).throw(ValueError('檢查備份失敗')))
    with pytest.raises(ValueError,match='檢查'):make()
    monkeypatch.undo();monkeypatch.setattr(settings(),'backup_folder',str(place));assert [p.name for p in place.iterdir()]==[first]
    monkeypatch.setattr(settings(),'backup_encryption_key','')
    with pytest.raises(ValueError,match='configure.sh'):make()
    monkeypatch.setattr(settings(),'backup_encryption_key','AGE-SECRET-KEY-1WRONG')
    with pytest.raises(ValueError,match='格式'):make()
    monkeypatch.setattr(backup.shutil,'disk_usage',lambda p:SimpleNamespace(free=50*2**20,total=2**30))
    with pytest.raises(ValueError,match='只剩 50 MB'):make()
    monkeypatch.setattr(settings(),'backup_folder',str(place/'missing'))
    with pytest.raises(ValueError,match='BACKUP_DIR'):make()
    assert [p.name for p in place.iterdir()]==[first]


@programs
def test_a_damaged_file_or_another_key_is_noticed(db,place,monkeypatch):
    path=place/make()['name'];whole=path.read_bytes();backup.check(path)
    for broken in (whole[:-1000],whole[:len(whole)//2]+bytes([whole[len(whole)//2]^1])+whole[len(whole)//2+1:]):
        path.write_bytes(broken)
        with pytest.raises(ValueError):backup.check(path)
        with pytest.raises(ValueError):backup.rehearse(path)
    path.write_bytes(whole);import subprocess
    monkeypatch.setattr(settings(),'backup_encryption_key',subprocess.run(['age-keygen'],capture_output=True,text=True).stdout.splitlines()[-1])
    with pytest.raises(ValueError,match='no identity matched'):backup.check(path)
    with backup.server().connect() as s:assert not s.scalar(text("select count(*) from pg_database where datname like :x"),{'x':OWNER_URL.database+'_restore%'})


@programs
def test_a_service_that_comes_back_while_restoring_changes_nothing(db,place,monkeypatch):
    db.add(Note(id='now',user_id='owner',instrument_id='TWSE:2330',content='現在'));db.commit();path=place/make()['name'];db.close();engine.dispose();real=backup.load_into
    def slow(path,name):
        rows=real(path,name);assert db.get(Note,'now');return rows   # connected again
    monkeypatch.setattr(backup,'load_into',slow)
    with pytest.raises(ValueError,match='連回資料庫'):backup.restore(path)
    db.rollback();assert db.get(Note,'now')
    with backup.server().connect() as s:assert not s.scalar(text("select count(*) from pg_database where datname like :x"),{'x':OWNER_URL.database+'_%'})


@programs
def test_page_button_settings_and_metrics(db,place):
    from app.core.metrics import DatabaseCollector
    def metric(name):return next(m.samples for m in DatabaseCollector().collect() if m.name==name)
    with TestClient(app) as c:
        empty=c.get('/api/v1/settings/backup').json();assert empty['last'] is None and empty['policy']=={'often':'daily','weekday':6,'time':'04:00','daily':7,'weekly':4} and empty['offsite'] is False
        assert metric('database_backup_age_seconds')==[]
        one,two=(c.post('/api/v1/backup').json() for _ in range(2));assert one['id']==two['id'] and one['queue']=='backup'
        make(manual=True);page=c.get('/api/v1/settings/backup').json()
        assert page['last']['manual'] and len(page['files'])==1 and page['free']>0 and page['job']['status']=='pending' and len(page['key'])==8
        assert settings().backup_encryption_key not in str(page) and str(place) not in str(page)
        assert 0<=metric('database_backup_age_seconds')[0].value<60 and metric('database_backup_size_bytes')[0].value==page['last']['bytes']
        assert c.put('/api/v1/settings/backup',json={'time':'04:30','daily':10,'weekly':0}).json()['policy']['daily']==10
        assert c.put('/api/v1/settings/backup',json={'time':'25:00'}).status_code==422 and c.put('/api/v1/settings/backup',json={'daily':0}).status_code==422


def test_how_often_and_when_it_is_late(db,monkeypatch):
    from datetime import datetime,timezone
    from app.core.metrics import DatabaseCollector
    def metric(name):db.commit();return [round(s.value/3600,1) for m in DatabaseCollector().collect() if m.name==name for s in m.samples]
    limit=lambda:metric('database_backup_overdue_after_seconds');clock=[datetime(2026,12,25,2,0,tzinfo=timezone.utc)];monkeypatch.setattr(backup,'now',lambda:clock[0])   # Friday, 10:00 in Taipei
    def later(**kw):clock[0]+=timedelta(**kw)
    with TestClient(app) as c:
        def choose(**kw):r=c.put('/api/v1/settings/backup',json=kw);assert r.status_code==200,r.text;return r.json()
        with transaction() as s:backup.locked(s,backup.STATE).value={'since':'2026-11-01T00:00:00+00:00','last':{'at':(clock[0]-timedelta(hours=6)).isoformat(),'bytes':1}}
        assert c.get('/api/v1/settings/backup').json()['next']=='2026-12-26T04:00:00+08:00' and limit()==[26]
        week=choose(often='weekly',weekday=6);assert week['next']=='2026-12-27T04:00:00+08:00' and week['policy']['daily']==7 and limit()==[7*24+2+6]   # counted from the change
        off=choose(often='off');later(days=400);off=c.get('/api/v1/settings/backup').json();assert off['next'] is None and not off['overdue'] and limit()==[]
        assert not choose(often='daily')['overdue'];later(hours=25);assert not c.get('/api/v1/settings/backup').json()['overdue']   # switched on again: not late at once
        later(hours=2);assert c.get('/api/v1/settings/backup').json()['overdue']
        assert choose(daily=9)['overdue'] and choose(time='05:00')['overdue'] is False   # keeping more does not start a new wait, another time does
        assert c.put('/api/v1/settings/backup',json={'often':'weekly','weekly':1}).status_code==422 and c.put('/api/v1/settings/backup',json={'often':'hourly'}).status_code==422


@programs
def test_what_stays_with_each_rhythm(db,place,monkeypatch):
    monkeypatch.setattr(backup,'write',lambda target,recipient:target.write_bytes(b'x') and {});monkeypatch.setattr(backup,'check',lambda path:None);monkeypatch.setattr(backup,'public_key',lambda secret:'x')
    old=[f'wealth-os-2026{m:02}{d:02}-040000-daily.dump.age' for m,d in ((10,4),(10,11),(10,18),(10,25),(11,1),(11,2),(11,3))]
    def left(**rule):
        for p in place.iterdir():p.unlink()
        for n in old:(place/n).write_bytes(b'x')
        with transaction() as s:backup.update(s,rule)
        make(manual=rule['often']=='off');return sorted(p.name[14:18] for p in place.iterdir() if p.name in old)
    assert left(often='off')==['1004','1011','1018','1025','1101','1102','1103']   # nothing made automatically is deleted
    assert left(often='weekly',weekly=3)==['1101','1103'] and len(left(often='daily',weekly=4))==7   # with the new one: three weeks


def test_before_the_first_backup_the_wait_is_counted(db):
    from datetime import datetime,timezone
    from app.core.metrics import DatabaseCollector
    with transaction() as s:backup.begin(s,datetime.now(timezone.utc)-timedelta(hours=30))
    with transaction() as s:backup.begin(s,datetime.now(timezone.utc))
    age=next(m.samples for m in DatabaseCollector().collect() if m.name=='database_backup_age_seconds')[0].value
    assert 29*3600<age<31*3600
