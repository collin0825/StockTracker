#!/usr/bin/env python3
"""Pull-based deployment for Wealth OS. Standard library only; see docs/deploy.md.

A timer runs `deploy.py run` on the host. It asks GHCR which commit the channel tag points
at and, when that changed, backs up the database, starts the release by its immutable
sha-tag, checks it, and goes back to the previous images if the check fails. Nothing on the
internet can reach the host, and GitHub holds no credentials for it.

The same timer is the outermost watchdog: when Podman or the site itself is down, nothing inside
the containers can say so, and this script sends the Telegram message instead.

  deploy.py install [--channel latest|dev|none] [--interval 300]  set up the state directory and timer
                                                                 (none = only watch, never update)
  deploy.py install --from FOLDER                                take over the data packed by export.sh on another host
  deploy.py run | status | rollback | sync-env | uninstall
  deploy.py restore FILE                                         put a daily backup back (docs/backup.md); the present data is kept aside
  deploy.py mute HOURS                                           no messages for a while (0 = on again)
"""
import argparse
import contextlib
import fcntl
import json
import os
import platform
import re
import shutil
import ssl
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

HOME=Path(os.environ.get('WOS_DEPLOY_HOME') or Path.home()/'.wealth-os')
PREFIX='ghcr.io/collin0825/stocktracker/'
IMAGES=('backend','web','webhook-gateway','prometheus','grafana')
LABEL='com.wealth-os.deploy'
COUNTS="""select schemaname||'.'||tablename,(xpath('/row/c/text()',query_to_xml(format('select count(*) as c from %I.%I',schemaname,tablename),false,true,'')))[1]::text
 from pg_tables where schemaname not in ('pg_catalog','information_schema') order by 1"""
REVISION='org.opencontainers.image.revision'
INDEX='application/vnd.oci.image.index.v1+json, application/vnd.docker.distribution.manifest.list.v2+json, application/vnd.oci.image.manifest.v1+json, application/vnd.docker.distribution.manifest.v2+json'
DEFAULTS={'channel':'latest','prefix':PREFIX,'interval':300,'keep_backups':5,'project':'twstock-research','web_url':'http://127.0.0.1:8088','health_timeout':240}


class DeployError(Exception):pass


def log(message):print(datetime.now().strftime('%Y-%m-%d %H:%M:%S'),message,flush=True)


def read_json(path,default):
    try:return json.loads(path.read_text())
    except FileNotFoundError:return default


def write_private(path,text):
    """Atomic, readable by this user only."""
    temp=path.with_name(path.name+'.tmp')
    with os.fdopen(os.open(temp,os.O_WRONLY|os.O_CREAT|os.O_TRUNC,0o600),'w') as f:f.write(text)
    temp.replace(path)


def setting(name):
    """A value from the private .env, '' when it is not there."""
    try:lines=(HOME/'.env').read_text().splitlines()
    except FileNotFoundError:return ''
    return next((x.partition('=')[2].strip() for x in reversed(lines) if x.startswith(name+'=')),'')


def set_setting(name,value):
    kept=[x for x in (HOME/'.env').read_text().splitlines() if not x.startswith(name+'=')]
    write_private(HOME/'.env','\n'.join([*kept,f'{name}={value}'])+'\n')


def load():return {**DEFAULTS,**read_json(HOME/'config.json',{})},read_json(HOME/'state.json',{})
def save_state(state):write_private(HOME/'state.json',json.dumps(state,indent=1,ensure_ascii=False))


# ---------- registry (read-only, no image is pulled to find out whether anything changed) ----------

def trust():
    """Certificate checks stay on. Some Homebrew/python.org builds find no root certificates; use the system's then."""
    context=ssl.create_default_context();bundle=Path('/etc/ssl/cert.pem')
    if not context.cert_store_stats()['x509_ca'] and bundle.is_file():context.load_verify_locations(bundle)
    return context


class Registry:
    def __init__(self,prefix,machine=None):
        host,_,self.repo=prefix.partition('/');self.machine=machine or platform.machine()
        self.host=host;self.base=('http' if host.split(':')[0] in ('localhost','127.0.0.1') else 'https')+'://'+host;self.tokens={};self.context=trust()

    def get(self,name,path,accept=INDEX):
        repo=self.repo+name;headers={'Accept':accept}
        if self.host=='ghcr.io':
            if repo not in self.tokens:
                with urllib.request.urlopen(f'https://ghcr.io/token?scope=repository:{repo}:pull&service=ghcr.io',timeout=20,context=self.context) as r:self.tokens[repo]=json.load(r)['token']
            token=self.tokens[repo]
        else:token=None
        request=urllib.request.Request(f'{self.base}/v2/{repo}/{path}',headers=headers)
        # Blobs redirect to a signed storage URL, which rejects a second credential.
        if token:request.add_unredirected_header('Authorization','Bearer '+token)
        with urllib.request.urlopen(request,timeout=20,context=self.context) as r:return json.load(r)

    def revision(self,name,tag):
        """Commit recorded in the image, or None when the tag does not exist."""
        try:manifest=self.get(name,'manifests/'+tag)
        except urllib.error.HTTPError as exc:
            if exc.code==404:return None
            if exc.code in (401,403):raise DeployError(f'{name}: GHCR 套件不是公開的，無法讀取') from None
            raise
        if 'manifests' in manifest:
            arch={'x86_64':'amd64','aarch64':'arm64'}.get(self.machine,self.machine)
            real=[m for m in manifest['manifests'] if m.get('platform',{}).get('os')=='linux']
            chosen=next((m for m in real if m['platform']['architecture']==arch),None)
            if not chosen:raise DeployError(f'{name}:{tag} 沒有 {arch} 映像')
            manifest=self.get(name,'manifests/'+chosen['digest'])
        config=self.get(name,'blobs/'+manifest['config']['digest'],'*/*')
        return (config.get('config',{}).get('Labels') or {}).get(REVISION)


def tag_of(revision):return 'sha-'+revision[:7]


def wanted(registry,channel,current=None):
    """The commit to run, once *every* image of it is published (the CI jobs finish at different times)."""
    revision=registry.revision('backend',channel)
    if not revision or not re.fullmatch(r'[0-9a-f]{40}',revision):return None,f'{channel} 還沒有可部署的映像'
    if revision==current:return revision,''
    behind=[n for n in IMAGES if registry.revision(n,tag_of(revision))!=revision]
    return (None,'等待映像發佈：'+'、'.join(behind)) if behind else (revision,'')


# ---------- host ----------

class Host:
    def __init__(self,config):
        self.config=config;self.engine=config.get('engine') or shutil.which('podman') or shutil.which('docker') or 'podman'
        self.database=config['project']+'-postgres-1'

    def run(self,*args,env=None,check=True,**kw):
        kw.setdefault('stdout',subprocess.PIPE);kw.setdefault('stderr',subprocess.PIPE)
        done=subprocess.run(args,env={**os.environ,**(env or {})},**kw)
        if check and done.returncode:
            # Compose mixes progress and the command line into stderr; keep the lines that say what went wrong.
            lines=[x.strip() for x in re.split(r'[\r\n]+',(done.stderr or b'').decode(errors='replace')) if x.strip() and not x.startswith('Error: executing ')]
            told=[x for x in lines if re.search(r'error|fail|unhealthy|denied|required|not found|no such',x,re.I)] or lines
            raise DeployError(f"{Path(str(args[0])).name} {args[1]} 失敗："+' / '.join(told[-3:])[-500:])
        return done

    def ready(self):return self.run(self.engine,'info',check=False).returncode==0

    def compose(self,release,*args,**kw):
        """`release` = {'prefix','tag','compose'}; compose files live next to the private .env."""
        profile=[x for service,name in (('webhook-gateway','funnel'),('mcp','mcp-server')) if self.running(service) for x in ('--profile',name)]
        return self.run(self.engine,'compose','-p',self.config['project'],'--project-directory',str(HOME),'-f',str(HOME/release['compose']),'--env-file',str(HOME/'.env'),*profile,*args,
                        env={'IMAGE_PREFIX':release['prefix'],'IMAGE_TAG':release['tag'],**self.backup_folder()},**kw)

    def backup_folder(self):
        """Daily backups go next to the ones made here before a deployment, unless .env names another place."""
        if setting('BACKUP_DIR'):return {}
        path=HOME/'backups'/'daily';path.mkdir(mode=0o700,parents=True,exist_ok=True)
        return {'BACKUP_DIR':str(path)}

    def backup_key(self,release):
        """A release with daily backups on a host whose settings are older than that."""
        if setting('BACKUP_ENCRYPTION_KEY'):return False
        out=self.run(self.engine,'run','--rm','--network','none','--entrypoint','age-keygen',f"{release['prefix']}backend:{release['tag']}",check=False).stdout.decode()
        found=re.search(r'^AGE-SECRET-KEY-1\w+$',out,re.M)
        if found:set_setting('BACKUP_ENCRYPTION_KEY',found[0])
        return bool(found)

    def running(self,service):
        out=self.run(self.engine,'inspect','--format','{{.State.Running}}',f"{self.config['project']}-{service}-1",check=False)
        return out.returncode==0 and out.stdout.strip()==b'true'

    def answers(self):
        """'' when the web page reaches the API, else what is wrong."""
        try:
            with urllib.request.urlopen(self.config['web_url']+'/api/v1/auth/status',timeout=5) as r:return '' if 'setup_required' in json.load(r) else 'API 回應格式不符'
        except (OSError,ValueError) as exc:return '網頁或 API 無回應：'+type(exc).__name__

    def problem(self):
        """For the watchdog: only what the containers cannot report themselves."""
        if not self.ready():return '容器引擎沒有在執行，整個系統停止中'
        down=[n for n in ('postgres','api','web','scheduler') if not self.running(n)]
        return '服務沒有在執行：'+'、'.join(down) if down else self.answers()

    def recipients(self):
        out=self.run(self.engine,'exec',f"{self.config['project']}-api-1",'python','-m','app.core.alerts','recipients',check=False,timeout=60)
        return json.loads(out.stdout) if out.returncode==0 else None  # None: a release without this command

    def current_image(self):
        """What runs now, so the very first deployment can also be undone."""
        out=self.run(self.engine,'inspect','--format','{{.Config.Image}}',f"{self.config['project']}-api-1",check=False).stdout.decode().strip()
        match=re.fullmatch(r'(.+)backend:([\w.-]+)',out)
        return {'prefix':match[1],'tag':match[2]} if match else None

    def pull(self,prefix,tag):
        for name in IMAGES:self.run(self.engine,'pull','-q',f'{prefix}{name}:{tag}')

    def release_compose(self,prefix,tag):
        # As root: the folder in the images up to 860a3e5 can only be entered by root.
        text=self.run(self.engine,'run','--rm','--network','none','--user','0','--entrypoint','cat',f'{prefix}backend:{tag}','/app/release/compose.yaml').stdout.decode()
        if 'IMAGE_TAG' not in text:raise DeployError('這個版本的映像沒有附 compose.yaml')
        return text

    def start_database(self,release):
        if not self.running('postgres'):self.compose(release,'up','-d','--no-build','--wait','postgres')

    def counts(self):
        """{table: rows}, to prove that a move lost nothing."""
        out=self.run(self.engine,'exec',self.database,'psql','-U','twstock','-d','twstock','-At','-F','\t','-v','ON_ERROR_STOP=1','-c',COUNTS).stdout.decode()
        return {k:int(v) for k,v in (x.split('\t') for x in out.splitlines())}

    def restore(self,release,path,expected):
        """Data moved from another host: into an empty database only, and all of it or nothing."""
        self.start_database(release)
        if self.counts():raise DeployError('這台主機的資料庫已經有資料，不會用搬來的資料覆蓋')
        with path.open('rb') as f:self.run(self.engine,'exec','-i',self.database,'pg_restore','-U','twstock','-d','twstock','--no-privileges','--single-transaction','--exit-on-error',stdin=f)
        found=self.counts();wrong=[k for k in expected.keys()|found.keys() if expected.get(k)!=found.get(k)]
        if wrong:raise DeployError('匯入後筆數不符：'+'、'.join(sorted(wrong)[:5]))
        return sum(found.values())

    def backup(self,release,keep):
        """Custom-format dump, verified readable before anything is changed."""
        self.start_database(release)
        folder=HOME/'backups';folder.mkdir(mode=0o700,exist_ok=True)
        path=folder/f"{datetime.now():%Y%m%d-%H%M%S}-before-{release['tag']}.dump"
        try:
            with os.fdopen(os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600),'wb') as f:self.run(self.engine,'exec',self.database,'pg_dump','-Fc','--no-privileges','-U','twstock','twstock',stdout=f)
            with path.open('rb') as f:self.run(self.engine,'exec','-i',self.database,'pg_restore','--list',stdin=f)
        except DeployError:path.unlink();raise  # a partial file must not count as one of the kept backups
        for old in sorted(folder.glob('*-before-*.dump'))[:-keep]:old.unlink()
        return path

    def keep_logs(self,release):
        """Going back recreates the containers and their logs are gone, so save them first."""
        path=HOME/'last-failure.log'
        write_private(path,'\n'.join(self.compose(release,*what,check=False).stdout.decode(errors='replace') for what in (('ps','-a'),('logs','--no-color','--tail','80','migrate','api','web'))))
        return path

    def services(self,release):
        names=self.compose(release,'config','--services').stdout.decode().split()
        return [n for n in names if n not in ('postgres','migrate')]

    def healthy(self,release,timeout):
        """All services up, the API ready and the web proxy reaching it, twice in a row."""
        deadline=time.monotonic()+timeout;good=0;reason='尚未檢查'
        names=self.services(release);want=f"{release['prefix']}backend:{release['tag']}"
        while time.monotonic()<deadline:
            down=[n for n in names if not self.running(n)]
            reason='未啟動：'+'、'.join(down) if down else ''
            if not reason:
                current=self.current_image() or {}
                if f"{current.get('prefix')}backend:{current.get('tag')}"!=want:reason='API 仍是舊映像'
            reason=reason or self.answers()
            good=0 if reason else good+1
            if good>=2:return
            time.sleep(3)
        raise DeployError('健康檢查未通過：'+reason)


# ---------- watchdog ----------

def telegram(person,text):
    """One message with the administrator's own bot. The URL holds the token, so errors stay unnamed."""
    request=urllib.request.Request(f"https://api.telegram.org/bot{person['token']}/sendMessage",data=json.dumps({'chat_id':person['chat_id'],'text':text}).encode(),headers={'Content-Type':'application/json'})
    try:
        with urllib.request.urlopen(request,timeout=20,context=trust()) as r:return bool(json.load(r).get('ok'))
    except (OSError,ValueError):return False


def tell(text):
    """True when at least one administrator got it. Recipients are cached because the database may be down."""
    watch=read_json(HOME/'watch.json',{})
    if watch.get('muted_until',0)>time.time():return True
    people=read_json(HOME/'alerts.json',{}).get('recipients',[])
    delivered=[telegram(p,text) for p in people]
    if people and not any(delivered):log('Telegram 訊息沒有送出，下次再試')
    return any(delivered)


def watch(host):
    """Two failed checks in a row (one timer interval apart) → one message; one more when it is back."""
    path=HOME/'watch.json';seen=read_json(path,{});before=dict(seen);problem=host.problem()
    if problem:
        seen['misses']=seen.get('misses',0)+1;seen.setdefault('since',datetime.now().strftime('%m/%d %H:%M'))
        if seen['misses']>=2 and not seen.get('told') and tell(f"【系統告警】\n▸ 嚴重｜{problem}（自 {seen['since']}）\n由這台主機的監看程式送出"):seen['told']=True;log('已通知：'+problem)
    else:
        if seen.get('told') and tell(f"【告警解除】\n▸ 系統已恢復運作（中斷自 {seen['since']}）"):seen.pop('told')
        if not seen.get('told'):seen={k:v for k,v in seen.items() if k=='muted_until'}
        cache=HOME/'alerts.json'
        if not cache.exists() or time.time()-cache.stat().st_mtime>900:
            people=host.recipients()
            if people is not None:write_private(cache,json.dumps({'recipients':people}))
    if seen!=before:write_private(path,json.dumps(seen,ensure_ascii=False))
    return problem


# ---------- commands ----------

@contextlib.contextmanager
def locked():
    HOME.mkdir(mode=0o700,parents=True,exist_ok=True)
    with (HOME/'lock').open('w') as f:
        try:fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:raise DeployError('另一個部署正在執行') from None
        yield


def start_previous(host,previous,timeout):
    """Old images without `migrate`: they would not know the newer schema revision. Migrations are
    additive, so the previous release runs on the new schema and no data is rolled back."""
    host.compose(previous,'up','-d','--no-build','--no-deps','--remove-orphans',*host.services(previous))
    host.healthy(previous,timeout)


def deploy(config,state,host,registry,revision):
    release={'prefix':config['prefix'],'tag':tag_of(revision),'revision':revision,'compose':f'compose-{tag_of(revision)}.yaml'}
    log(f"新版本 {release['tag']}：下載映像")
    host.pull(release['prefix'],release['tag'])
    write_private(HOME/release['compose'],host.release_compose(release['prefix'],release['tag']))
    if host.backup_key(release):log(f'已產生備份加密金鑰；請把 {HOME}/.env 的 BACKUP_ENCRYPTION_KEY 另外保管一份，否則備份救不回來')
    host.compose(release,'config','-q')  # e.g. a variable this release needs is missing from .env
    previous=state.get('current')
    if not previous:
        running=host.current_image()
        if running and f"{running['prefix']}{running['tag']}"!=f"{release['prefix']}{release['tag']}":previous={**running,'revision':None,'compose':release['compose']}
    moved=HOME/'restore.dump'
    if moved.exists():
        log(f"匯入搬移的資料：{host.restore(release,moved,read_json(HOME/'restore.json',{}))} 筆，與原主機一致")
        (HOME/'backups').mkdir(mode=0o700,exist_ok=True);moved.replace(HOME/'backups'/f'{datetime.now():%Y%m%d-%H%M%S}-moved.dump')
    else:log('備份資料庫：'+host.backup(release,config['keep_backups']).name)
    try:
        host.compose(release,'up','-d','--no-build','--remove-orphans')
        host.healthy(release,config['health_timeout'])
    except DeployError as exc:
        state['failed']={'revision':revision,'at':datetime.now().isoformat(timespec='seconds'),'error':str(exc)}
        save_state(state);log(f'部署失敗：{exc}');log(f'容器紀錄已保存到 {host.keep_logs(release)}')
        if not previous:raise
        log(f"回復到 {previous['tag']}");start_previous(host,previous,config['health_timeout'])
        raise DeployError(f"{release['tag']} 部署失敗，已回復到 {previous['tag']}；同一版本不會自動重試") from None
    state.pop('failed',None)
    state.update(previous=previous,current={**release,'at':datetime.now().isoformat(timespec='seconds')});save_state(state)
    keep={release['compose'],(previous or {}).get('compose')}
    for old in HOME.glob('compose-sha-*.yaml'):
        if old.name not in keep:old.unlink()
    log(f"已部署 {release['tag']}")


def note(state,message):
    """Log a waiting state once, not every five minutes."""
    if state.get('note')!=message:log(message);state['note']=message;save_state(state)


def cmd_run(args):
    with locked():
        config,state=load();host=Host(config)
        try:watch(host)
        except Exception as exc:log(f'監看檢查未完成：{type(exc).__name__}')  # must never block a deployment
        if config['channel']=='none':return
        registry=Registry(config['prefix'])
        if not host.ready():note(state,'容器引擎沒有在執行，等它啟動');return
        current=(state.get('current') or {}).get('revision')
        revision,why=wanted(registry,config['channel'],current)
        if not revision:note(state,why);return
        if revision==current:return
        if not args.force:
            if revision==(state.get('failed') or {}).get('revision'):return
            if revision==state.get('held'):return
        state.pop('held',None);state.pop('note',None)
        try:deploy(config,state,host,registry,revision)
        except DeployError:
            # A failed download or backup is retried every time; one message per version is enough.
            if state.get('told_failed')!=revision and tell(f'【部署失敗】\n▸ {tag_of(revision)} 沒有上線；原因在主機的 {HOME}/deploy.log'):state['told_failed']=revision;save_state(state)
            raise
        tell(f'【已更新】\n▸ 新版本 {tag_of(revision)} 已上線')


def cmd_rollback(args):
    with locked():
        config,state=load();current,previous=state.get('current'),state.get('previous')
        if not previous:raise DeployError('沒有上一個版本可以回復')
        log(f"回復到 {previous['tag']}");start_previous(Host(config),previous,config['health_timeout'])
        # Hold the version just left, or the next timer run would install it again.
        state.update(current=previous,previous=None,held=(current or {}).get('revision'));save_state(state)
        log('完成；有更新的版本發佈時會再自動部署')


def cmd_restore(args):
    """The present database is only renamed, so this can be undone. Whatever happens, the services start again."""
    with locked():
        config,state=load();release=state.get('current');host=Host(config)
        if not release:raise DeployError('這台主機還沒有用自動部署安裝過；手動步驟見 docs/backup.md')
        log('停止服務並還原 '+args.file);host.compose(release,'stop',*host.services(release))
        try:log(host.compose(release,'run','--rm','--no-deps','-T','backup','python','-m','app.core.backup','restore',args.file).stdout.decode().strip())
        finally:host.compose(release,'up','-d','--no-build')
        host.healthy(release,config['health_timeout']);log('服務已重新啟動')


def cmd_status(args):
    config,state=load()
    print(json.dumps({'home':str(HOME),'channel':config['channel'],**{k:state.get(k) for k in ('current','previous','failed','held')}},indent=1,ensure_ascii=False))


def cmd_mute(args):
    HOME.mkdir(mode=0o700,parents=True,exist_ok=True)
    seen=read_json(HOME/'watch.json',{});seen['muted_until']=time.time()+args.hours*3600;write_private(HOME/'watch.json',json.dumps(seen))
    log(f'{args.hours:g} 小時內不送出主機監看訊息' if args.hours else '主機監看訊息已恢復')


def env_source(args):
    """The file named now, else the one used at install, else the project's own."""
    return Path(args.env_file or load()[0].get('env_file') or Path(__file__).resolve().parents[1]/'.env').expanduser().resolve()


def cmd_sync_env(args):
    source=env_source(args)
    if not source.is_file():raise DeployError(f'找不到 {source}')
    key=setting('BACKUP_ENCRYPTION_KEY');write_private(HOME/'.env',source.read_text())
    if key and not setting('BACKUP_ENCRYPTION_KEY'):set_setting('BACKUP_ENCRYPTION_KEY',key)   # made on this host; existing backups need it
    log(f'已更新 {HOME}/.env')


def timer_files(config):
    python=shutil.which('python3') or sys.executable
    path=os.pathsep.join(dict.fromkeys([str(Path(shutil.which(x)).parent) for x in ('podman','docker','docker-compose') if shutil.which(x)]+['/usr/local/bin','/opt/homebrew/bin','/usr/bin','/bin','/usr/sbin','/sbin']))
    if platform.system()=='Darwin':
        from plistlib import dumps
        job={'Label':LABEL,'ProgramArguments':[python,str(HOME/'deploy.py'),'run'],'StartInterval':config['interval'],'RunAtLoad':True,'ProcessType':'Background','LowPriorityIO':True,
             'EnvironmentVariables':{'PATH':path,'WOS_DEPLOY_HOME':str(HOME)},'WorkingDirectory':str(HOME),'StandardOutPath':str(HOME/'deploy.log'),'StandardErrorPath':str(HOME/'deploy.log')}
        return {Path.home()/'Library/LaunchAgents'/(LABEL+'.plist'):dumps(job).decode()}
    # As root (a dedicated server) it is a system service and needs no login; otherwise it belongs to the user.
    unit=Path('/etc/systemd/system') if os.geteuid()==0 else Path.home()/'.config/systemd/user'
    return {unit/'wealth-os-deploy.service':f'[Unit]\nDescription=Wealth OS deployment\n[Service]\nType=oneshot\nEnvironment=PATH={path} WOS_DEPLOY_HOME={HOME}\nWorkingDirectory={HOME}\nExecStart={python} {HOME}/deploy.py run\nStandardOutput=append:{HOME}/deploy.log\nStandardError=append:{HOME}/deploy.log\n',
            unit/'wealth-os-deploy.timer':f"[Unit]\nDescription=Check for a new Wealth OS release\n[Timer]\nOnBootSec=60\nOnUnitInactiveSec={config['interval']}\n[Install]\nWantedBy=timers.target\n"}


def systemctl(*args,**kw):return subprocess.run(['systemctl',*([] if os.geteuid()==0 else ['--user']),*args],**kw)


def take_over(folder):
    """First half of a move on the new host: keep the packed data for the first deployment."""
    if load()[1].get('current'):raise DeployError('這台主機已經安裝過，不會用搬來的資料覆蓋')
    for name in ('database.dump','counts.json','wealth-os.env'):
        if not (folder/name).is_file():raise DeployError(f'{folder} 裡沒有 {name}')
    write_private(HOME/'.env',(folder/'wealth-os.env').read_text());write_private(HOME/'restore.json',(folder/'counts.json').read_text())
    with os.fdopen(os.open(HOME/'restore.tmp',os.O_WRONLY|os.O_CREAT|os.O_TRUNC,0o600),'wb') as out,(folder/'database.dump').open('rb') as data:shutil.copyfileobj(data,out)
    (HOME/'restore.tmp').replace(HOME/'restore.dump')


def cmd_install(args):
    HOME.mkdir(mode=0o700,parents=True,exist_ok=True);HOME.chmod(0o700)
    if args.bundle:take_over(Path(args.bundle).expanduser());args.env_file=str(HOME/'.env')
    config=load()[0];config={**config,'channel':args.channel or config['channel'],'interval':args.interval or config['interval'],'env_file':str(env_source(args))}
    write_private(HOME/'config.json',json.dumps(config,indent=1))
    cmd_sync_env(args)
    if Path(__file__).resolve()!=(HOME/'deploy.py').resolve():shutil.copyfile(__file__,HOME/'deploy.py')
    files=timer_files(config)
    for path,text in files.items():path.parent.mkdir(parents=True,exist_ok=True);path.write_text(text)
    if platform.system()=='Darwin':
        plist=str(next(iter(files)));domain=f'gui/{os.getuid()}'
        subprocess.run(['launchctl','bootout',domain,plist],capture_output=True)
        subprocess.run(['launchctl','bootstrap',domain,plist],check=True)
    else:
        systemctl('daemon-reload',check=True);systemctl('enable','--now','wealth-os-deploy.timer',check=True)
    what='只監看，不自動更新' if config['channel']=='none' else f"檢查 {config['prefix']}*:{config['channel']}"
    log(f"已安裝：每 {config['interval']} 秒{what}；紀錄在 {HOME}/deploy.log")


def cmd_uninstall(args):
    """Stops automatic deployment. The running containers, data and backups are left alone."""
    files=timer_files(load()[0])
    if platform.system()=='Darwin':subprocess.run(['launchctl','bootout',f'gui/{os.getuid()}',str(next(iter(files)))],capture_output=True)
    else:systemctl('disable','--now','wealth-os-deploy.timer',capture_output=True)
    for path in files:path.unlink(missing_ok=True)
    log(f'已停止自動部署；{HOME} 內的設定與備份保留')


def main():
    parser=argparse.ArgumentParser(description=__doc__,formatter_class=argparse.RawDescriptionHelpFormatter);sub=parser.add_subparsers(dest='command',required=True)
    install=sub.add_parser('install');install.add_argument('--channel',choices=['latest','dev','none']);install.add_argument('--interval',type=int);install.add_argument('--env-file');install.add_argument('--from',dest='bundle',metavar='FOLDER',help='made by export.sh on the previous host');install.set_defaults(fn=cmd_install)
    run=sub.add_parser('run');run.add_argument('--force',action='store_true',help='also retry a version that failed or was rolled back');run.set_defaults(fn=cmd_run)
    env=sub.add_parser('sync-env');env.add_argument('--env-file',help='default: the file used at install');env.set_defaults(fn=cmd_sync_env)
    back=sub.add_parser('restore');back.add_argument('file',help='a file name from `python -m app.core.backup list` in the backup container');back.set_defaults(fn=cmd_restore)
    mute=sub.add_parser('mute');mute.add_argument('hours',type=float);mute.set_defaults(fn=cmd_mute)
    for name,fn in (('status',cmd_status),('rollback',cmd_rollback),('uninstall',cmd_uninstall)):sub.add_parser(name).set_defaults(fn=fn)
    args=parser.parse_args()
    try:args.fn(args)
    except DeployError as exc:log(f'錯誤：{exc}');raise SystemExit(1)
    except (OSError,urllib.error.URLError) as exc:log(f'無法完成檢查（{type(exc).__name__}），下次再試');raise SystemExit(1)


if __name__=='__main__':main()
