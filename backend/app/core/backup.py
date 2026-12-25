"""Encrypted backups of the whole database, made by the `backup` service (docs/backup.md).

pg_dump → age → a temporary file, which is decrypted and read to its end before it gets its real name; only
then are older backups thinned out. A failed run therefore never costs a good backup, and nothing is ever
written in the clear. `age` is an ordinary program (https://age-encryption.org): with the key, a backup can
be opened on any computer without this application.

A file alone is worthless on purpose. Restoring needs BACKUP_ENCRYPTION_KEY to open it, and the API keys and
bot tokens inside stay encrypted with CREDENTIAL_ENCRYPTION_KEY. Neither key is in the database or the file.

    python -m app.core.backup list | check FILE | rehearse [FILE] | restore FILE
"""
import hashlib
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import date,datetime,timedelta
from pathlib import Path
from sqlalchemy import NullPool,create_engine,select,text
from sqlalchemy.exc import DBAPIError
from ..config import settings
from ..db import OWNER_URL,now,owner_engine,transaction
from ..models import AppSetting,Job
from .catchup import TZ,daily,locked

log=logging.getLogger(__name__)
TOOLS=Path('/opt/postgres')   # pg_dump and pg_restore of the server's own version, see backend/Dockerfile
STATE='backup_state'
KIND='database_backup'
MANUAL=3                      # made by hand; counted on their own, so a click cannot push out a daily one
NAME=re.compile(r'wealth-os-(\d{8})-(\d{6})-(daily|manual)\.dump\.age')
ROWS="""select schemaname||'.'||tablename,(xpath('/row/c/text()',query_to_xml(format('select count(*) as c from %I.%I',schemaname,tablename),false,true,'')))[1]::text::bigint
 from pg_tables where schemaname not in ('pg_catalog','information_schema') order by 1"""


OVERDUE={'daily':timedelta(hours=26),'weekly':timedelta(days=7,hours=2)}   # `off`: only by hand, nothing is expected


def policy(db):
    row=db.get(AppSetting,'backup');return {'often':'daily','weekday':6,'time':'04:00','daily':7,'weekly':4,**(row.value if row else {})}


def update(db,changes):
    """Another rhythm counts from now on: it must not look overdue because the one before was slower, or off."""
    before=policy(db);rule={**before,**changes}
    if rule['often']=='weekly' and rule['weekly']<2:raise ValueError('每週備份至少要保留 2 週')
    locked(db,'backup').value=rule
    if rhythm(rule)!=rhythm(before):row=locked(db,STATE);row.value={**row.value,'since':now().isoformat()}
    return rule


def rhythm(rule):return None if rule['often']=='off' else f"{rule['weekday']} {rule['time']}" if rule['often']=='weekly' else rule['time']


def planned(rule):
    """times(start,end) for the clock of core/catchup.py."""
    every=daily(rule['time']);return every if rule['often']=='daily' else lambda start,end:[t for t in every(start,end) if t.weekday()==rule['weekday']]


def overdue_after(rule,known):
    """The age in seconds from which the last backup is too old, or None when none is expected."""
    if rule['often']=='off':return None
    last=known.get('last');waited=datetime.fromisoformat(known['since'])-datetime.fromisoformat(last['at']) if last and known.get('since') else timedelta()
    return (OVERDUE[rule['often']]+max(waited,timedelta())).total_seconds()


def age(known):
    """Seconds since the last good backup; before the first one, since backups are expected."""
    start=known['last']['at'] if known.get('last') else known.get('since');return start and (now()-datetime.fromisoformat(start)).total_seconds()


def size(n):return f'{n/2**30:.1f} GB' if n>=2**30 else f'{n/2**20:.0f} MB'


# ---------- which files stay ----------

def outdated(names,daily,weekly,manual=MANUAL):
    """The newest backup of each of the last `daily` days, then the newest of each of `weekly` weeks before that."""
    found=sorted((m[1],m[2],m[3],n) for n in names if (m:=NAME.fullmatch(n)));days,weeks,by_hand,drop=[],[],0,[]
    for day,_,kind,name in reversed(found):
        if kind=='manual':
            by_hand+=1
            if by_hand>manual:drop.append(name)
        elif day in days:drop.append(name)
        elif len(days)<daily:days.append(day)
        else:
            week=date.fromisoformat(day).isocalendar()[:2]
            if week in weeks or len(weeks)>=weekly:drop.append(name)
            else:weeks.append(week)
    return drop


# ---------- programs ----------

def key():
    value=settings().backup_encryption_key.strip()
    if not value:raise ValueError('還沒有備份加密金鑰：執行 sh scripts/configure.sh，再重新啟動 backup 服務')
    return value.encode()


def public_key(secret):
    done=subprocess.run(['age-keygen','-y'],input=secret,capture_output=True)
    if done.returncode:raise ValueError('BACKUP_ENCRYPTION_KEY 格式不正確')
    return done.stdout.decode().strip()


def fingerprint(secret):return hashlib.sha256(public_key(secret).encode()).hexdigest()[:8]


def postgres(database=None):
    """Environment for the PostgreSQL programs: the owner, because row security hides rows from everyone else."""
    return {**os.environ,'LD_LIBRARY_PATH':str(TOOLS/'lib'),'PGHOST':OWNER_URL.host,'PGPORT':str(OWNER_URL.port or 5432),'PGUSER':OWNER_URL.username,'PGPASSWORD':OWNER_URL.password or '','PGDATABASE':database or OWNER_URL.database}


def pipe(first,second,out,env,what):
    """first | second > out, and both must succeed."""
    with tempfile.TemporaryFile() as told:
        a=subprocess.Popen(first,stdout=subprocess.PIPE,stderr=told,stdin=subprocess.PIPE if 'age' in first[0] else subprocess.DEVNULL,env=env)
        b=subprocess.Popen(second,stdin=a.stdout,stdout=out,stderr=told,env=env);a.stdout.close()
        if a.stdin:
            try:a.stdin.write(key());a.stdin.close()
            except BrokenPipeError:pass
        if b.wait()|a.wait():
            told.seek(0);lines=[x for x in told.read().decode(errors='replace').splitlines() if x.strip()]
            raise ValueError(what+'失敗：'+next((x for x in lines if 'error' in x.lower()),' '.join(lines) or '沒有說明')[:300])


def opened(path,*command,what,env=None):
    """Decrypts `path` into a command. The key goes through a pipe, never onto a disk or a command line."""
    pipe(['age','-d','-i','-',str(path)],[str(TOOLS/command[0]),*command[1:]],subprocess.DEVNULL,env or postgres(),what)


def check(path):
    """Reads every byte: a file that was cut off or changed does not decrypt, a broken dump does not parse."""
    opened(path,'pg_restore','-f','/dev/null',what='檢查備份')


# ---------- making one ----------

def folder():
    path=Path(settings().backup_folder)
    if not path.is_dir():raise ValueError('找不到備份位置，請檢查 BACKUP_DIR')
    return path


def files():return sorted((p for p in folder().iterdir() if NAME.fullmatch(p.name)),key=lambda p:p.name,reverse=True)


def write(target,recipient):
    """Dumps one moment of the database into `target` and returns the number of rows of every table at that moment."""
    with owner_engine.connect().execution_options(isolation_level='REPEATABLE READ') as db:
        snapshot=db.scalar(text('select pg_export_snapshot()'));rows={k:n for k,n in db.execute(text(ROWS))}
        with os.fdopen(os.open(target,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600),'wb') as out:
            pipe([str(TOOLS/'pg_dump'),'-Fc','--no-privileges','--snapshot',snapshot],['age','-r',recipient],out,postgres(),'匯出資料庫')
            out.flush();os.fsync(out.fileno())
    return rows


def make(db,manual=False):
    """The job. Returns what administrators see in the job list."""
    if not db.scalar(text("select pg_try_advisory_xact_lock(hashtext('database-backup'))")):raise ValueError('另一個備份正在執行')
    started=time.monotonic();place=folder();secret=key();before=load(db);last=(before.get('last') or {}).get('bytes',0)
    for old in place.glob('.wealth-os-*.partial'):old.unlink()   # from a run that was cut off
    free=shutil.disk_usage(place).free
    if free<last*1.2+100*2**20:raise ValueError(f'備份位置只剩 {size(free)}，不夠放新的備份；舊的備份都還在')
    stamp=now();name=f"wealth-os-{stamp.astimezone(TZ):%Y%m%d-%H%M%S}-{'manual' if manual else 'daily'}.dump.age";partial=place/f'.{name}.partial'
    try:
        rows=write(partial,public_key(secret));check(partial)
        partial.replace(place/name)
    finally:partial.unlink(missing_ok=True)
    rule=policy(db);keep={'daily':(rule['daily'],rule['weekly']),'weekly':(0,rule['weekly']),'off':(10**6,0)}[rule['often']]   # switched off: what was made automatically stays
    for old in outdated([p.name for p in files()],*keep):(place/old).unlink()
    usage=shutil.disk_usage(place);kept=files();done={'at':stamp.isoformat(),'name':name,'bytes':(place/name).stat().st_size,'seconds':round(time.monotonic()-started,1),'manual':manual,'rows':sum(rows.values())}
    locked(db,STATE).value={**before,'last':done,'tables':rows,'key':fingerprint(secret),'free':usage.free,'total':usage.total,
        'files':[{'name':p.name,'bytes':p.stat().st_size,'kind':NAME.fullmatch(p.name)[3]} for p in kept]}
    return {'message':f"備份完成：{size(done['bytes'])}，{done['rows']:,} 筆，已確認可以讀取；共保留 {len(kept)} 份",**done}


# ---------- for the page, the scheduler and the metrics ----------

def load(db):
    row=db.get(AppSetting,STATE);return dict(row.value) if row else {}


def begin(db,stamp):
    """From here on a backup is expected, so a computer that never makes one is noticed as well."""
    if not load(db):locked(db,STATE).value={'since':stamp.isoformat()}


def request(db):
    """A backup now; a second click does not make a second one."""
    from ..workflows import enqueue
    waiting=db.scalar(select(Job).where(Job.kind==KIND,Job.status.in_(['pending','running'])).order_by(Job.created_at).limit(1))
    return waiting or enqueue(db,KIND,{'manual':True},queue='backup',priority=0)


def state(db):
    s=load(db);rule=policy(db);stamp=now();limit=overdue_after(rule,s);old=age(s)
    coming=None if rule['often']=='off' else next(t for t in planned(rule)(stamp,stamp+timedelta(days=8)) if t>stamp)
    job=db.scalar(select(Job).where(Job.kind==KIND).order_by(Job.created_at.desc()).limit(1))
    return {'policy':rule,'next':coming and coming.isoformat(),'overdue':bool(limit and old and old>limit),'offsite':settings().backup_offsite,
        **{k:s.get(k) for k in ('last','free','total','key')},'files':s.get('files',[]),'manual_kept':MANUAL,
        'job':{'id':job.id,'status':job.status,'error':job.error,'at':job.updated_at.isoformat()} if job else None}


def watch_space():
    """Measured whenever Prometheus asks, so a disk that fills up is noticed before the next backup fails."""
    from prometheus_client import Gauge
    Gauge('database_backup_free_bytes','Free space where backups are kept').set_function(lambda:shutil.disk_usage(folder()).free)


# ---------- getting it back ----------

def server():return create_engine(OWNER_URL.set(database='postgres'),isolation_level='AUTOCOMMIT',poolclass=NullPool)


def quoted(name):return '"'+name.replace('"','""')+'"'


def load_into(path,name):
    """A new database with everything from the file, or an error: nothing is skipped."""
    with server().connect() as db:
        db.execute(text(f'DROP DATABASE IF EXISTS {quoted(name)}'));db.execute(text(f'CREATE DATABASE {quoted(name)}'))
    try:
        opened(path,'pg_restore','-d',name,'--no-privileges','--single-transaction','--exit-on-error',what='還原',env=postgres(name))
        engine=create_engine(OWNER_URL.set(database=name),poolclass=NullPool)
        with engine.connect() as db:return {k:n for k,n in db.execute(text(ROWS))}
    except BaseException:
        remove(name);raise


def remove(name):
    with server().connect() as db:db.execute(text(f'DROP DATABASE IF EXISTS {quoted(name)}'))


def rehearse(path):
    """Restores into a database of its own, compares every table, and removes it again. The real one is not touched."""
    name=OWNER_URL.database+'_restore_check';found=load_into(path,name);remove(name)
    with transaction() as db:known=load(db)
    if (known.get('last') or {}).get('name')!=path.name:return found,None
    expected=known['tables'];return found,sorted(k for k in expected.keys()|found.keys() if expected.get(k)!=found.get(k))


def rename(db,old,new):db.execute(text(f'ALTER DATABASE {quoted(old)} RENAME TO {quoted(new)}'))


def restore(path):
    """Replaces the database, by renaming: the present one is only set aside once the backup is completely back.
    For a container of its own while every service is stopped: a service that loses its database restarts, and
    would take a restore running inside it along."""
    current=OWNER_URL.database;fresh=current+'_restored';aside=f'{current}_before_{now().astimezone(TZ):%Y%m%d_%H%M%S}'
    for _ in range(20):   # a service that was stopped this moment is listed a little longer; PostgreSQL ends its own cleaning by itself
        with server().connect() as db:others=db.scalar(text("select count(*) from pg_stat_activity where datname=:d and backend_type='client backend'"),{'d':current})
        if not others:break
        time.sleep(.1)
    if others:raise ValueError(f'還有 {others} 個連線在使用資料庫，請先停止其他服務；資料沒有更動')
    rows=load_into(path,fresh)
    with server().connect() as db:
        try:rename(db,current,aside)
        except DBAPIError:
            remove(fresh);raise ValueError('有服務在還原期間連回資料庫，請先停止其他服務；資料沒有更動') from None
        try:rename(db,fresh,current)
        except DBAPIError:rename(db,aside,current);remove(fresh);raise
    return rows,aside


def chosen(name):
    if name:
        path=Path(name) if '/' in name else folder()/name
        if not path.is_file():raise ValueError('找不到這個備份檔：'+name)
        return path
    kept=files()
    if not kept:raise ValueError('還沒有任何備份')
    return kept[0]


def main(command='list',name=None):
    if command=='list':
        for p in files():print(f'{p.name}  {size(p.stat().st_size)}')
    elif command=='check':check(chosen(name));print('可以解密，並且完整讀到最後')
    elif command=='rehearse':
        path=chosen(name);found,wrong=rehearse(path);print(f'{path.name}：還原 {len(found)} 個資料表，共 {sum(found.values()):,} 筆')
        if wrong:raise ValueError('筆數和備份當時不同：'+'、'.join(wrong[:10]))
        print('每個資料表的筆數都和備份當時相同；臨時資料庫已刪除' if wrong is not None else '這不是最近一次備份，沒有當時的筆數可以比對；臨時資料庫已刪除')
    elif command=='restore' and name:
        rows,aside=restore(chosen(name));print(f'已還原 {sum(rows.values()):,} 筆。原本的資料庫改名為 {aside}，確認沒問題後再刪除。現在可以啟動其他服務')
    else:raise ValueError('用法：python -m app.core.backup list | check 檔名 | rehearse [檔名] | restore 檔名')


if __name__=='__main__':
    try:main(*sys.argv[1:3])
    except ValueError as exc:print(exc,file=sys.stderr);raise SystemExit(1)
