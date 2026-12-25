"""Deployment decisions, with the registry and container engine replaced by fakes.
Run: python3 -m unittest discover -s scripts/tests"""
import contextlib
import importlib.util
import io
import json
import stat
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

spec=importlib.util.spec_from_file_location('deploy',Path(__file__).resolve().parents[1]/'deploy.py')
deploy=importlib.util.module_from_spec(spec);spec.loader.exec_module(deploy)
A,B,C=('a'*40,'b'*40,'c'*40)


class Registry:
    """channel -> commit, plus which images of each commit are already published."""
    def __init__(self,head,missing=()):self.head=head;self.missing=set(missing);self.asked=0
    def revision(self,name,tag):
        self.asked+=1
        if tag in ('latest','dev'):return self.head
        return next((r for r in (A,B,C) if deploy.tag_of(r)==tag and name not in self.missing),None)


class Host:
    def __init__(self,broken=(),image=None,up=True):self.calls=[];self.broken=set(broken);self.image=image;self.up=up
    def ready(self):return self.up
    def problem(self):return ''
    def recipients(self):return None
    def pull(self,prefix,tag):self.calls.append(('pull',tag))
    def release_compose(self,prefix,tag):return 'image: ${IMAGE_TAG}'
    def backup_key(self,release):return False
    def compose(self,release,*args):
        self.calls.append((args[0],release['tag'],*[a for a in args[1:] if a in ('--no-deps',)]))
        if args[0]=='run' and 'unreadable' in args[-1]:raise deploy.DeployError('檢查備份失敗')
        return SimpleNamespace(stdout=b'ok')
    def current_image(self):return self.image
    def backup(self,release,keep):self.calls.append(('backup',release['tag']));return Path('x.dump')
    def services(self,release):return ['api','web']
    def keep_logs(self,release):self.calls.append(('logs',release['tag']));return Path('x.log')
    def healthy(self,release,timeout):
        if release['tag'] in self.broken:raise deploy.DeployError('健康檢查未通過')
    def restore(self,release,path,expected):self.calls.append(('restore',path.read_bytes(),expected));return sum(expected.values())


class Case(unittest.TestCase):
    def setUp(self):
        folder=tempfile.TemporaryDirectory();self.addCleanup(folder.cleanup)
        self.saved=(deploy.HOME,deploy.Host,deploy.Registry);self.addCleanup(self.restore)
        deploy.HOME=Path(folder.name)/'home'

    def restore(self):deploy.HOME,deploy.Host,deploy.Registry=self.saved

    def run_once(self,registry,host,command='cmd_run',**args):
        deploy.Host=lambda config:host;deploy.Registry=lambda prefix:registry;self.output=io.StringIO()
        with contextlib.redirect_stdout(self.output):getattr(deploy,command)(SimpleNamespace(force=False,**args) if 'force' not in args else SimpleNamespace(**args))
        return deploy.load()[1]

    def fails(self,*args,**kw):
        with self.assertRaises(deploy.DeployError) as caught:self.run_once(*args,**kw)
        return str(caught.exception)


class DeployTest(Case):
    def test_new_commit_is_backed_up_then_started(self):
        host=Host();state=self.run_once(Registry(A),host)
        self.assertEqual(state['current']['revision'],A)
        steps=[c[0] for c in host.calls]
        self.assertLess(steps.index('pull'),steps.index('backup'));self.assertLess(steps.index('backup'),steps.index('up'))

    def test_same_commit_does_nothing_and_asks_only_once(self):
        self.run_once(Registry(A),Host());host,registry=Host(),Registry(A);self.run_once(registry,host)
        self.assertEqual((host.calls,registry.asked),([],1))

    def test_waits_until_every_image_is_published(self):
        host=Host();state=self.run_once(Registry(A,missing=['grafana']),host)
        self.assertNotIn('current',state);self.assertEqual(host.calls,[]);self.assertIn('grafana',self.output.getvalue())
        self.run_once(Registry(A,missing=['grafana']),host);self.assertEqual(self.output.getvalue(),'')  # logged once
        self.assertEqual(self.run_once(Registry(A),host)['current']['revision'],A)

    def test_missing_channel_and_stopped_engine_change_nothing(self):
        host=Host();self.assertNotIn('current',self.run_once(Registry(None),host))
        self.assertNotIn('current',self.run_once(Registry(A),Host(up=False)));self.assertEqual(host.calls,[])

    def test_broken_release_goes_back_without_running_old_migrations(self):
        self.run_once(Registry(A),Host());host=Host(broken=[deploy.tag_of(B)])
        self.assertIn('已回復到 sha-aaaaaaa',self.fails(Registry(B),host))
        self.assertEqual(host.calls[-1],('up',deploy.tag_of(A),'--no-deps'))
        self.assertLess(host.calls.index(('logs',deploy.tag_of(B))),len(host.calls)-1)  # saved before the containers are replaced
        state=deploy.load()[1];self.assertEqual((state['current']['revision'],state['failed']['revision']),(A,B))

    def test_failed_release_is_not_retried_until_a_newer_one_or_force(self):
        self.run_once(Registry(A),Host());self.fails(Registry(B),Host(broken=[deploy.tag_of(B)]))
        host=Host();self.run_once(Registry(B),host);self.assertEqual(host.calls,[])
        self.assertEqual(self.run_once(Registry(C),host)['current']['revision'],C)
        self.assertNotIn('failed',deploy.load()[1])

    def test_force_retries_a_failed_release(self):
        self.run_once(Registry(A),Host());self.fails(Registry(B),Host(broken=[deploy.tag_of(B)]))
        self.assertEqual(self.run_once(Registry(B),Host(),force=True)['current']['revision'],B)

    def test_first_deployment_can_return_to_locally_built_images(self):
        host=Host(broken=[deploy.tag_of(A)],image={'prefix':'localhost/twstock-','tag':'0.2'})
        self.assertIn('已回復到 0.2',self.fails(Registry(A),host));self.assertEqual(host.calls[-1],('up','0.2','--no-deps'))

    def test_first_deployment_without_anything_running_reports_the_failure(self):
        self.fails(Registry(A),Host(broken=[deploy.tag_of(A)]));self.assertEqual(deploy.load()[1]['failed']['revision'],A)

    def test_manual_rollback_is_not_undone_by_the_timer(self):
        self.run_once(Registry(A),Host());self.run_once(Registry(B),Host())
        self.assertEqual(self.run_once(Registry(B),Host(),'cmd_rollback')['current']['revision'],A)
        host=Host();self.run_once(Registry(B),host);self.assertEqual(host.calls,[])
        self.assertEqual(self.run_once(Registry(C),host)['current']['revision'],C)
        self.assertNotIn('held',deploy.load()[1])

    def test_rollback_needs_a_previous_release(self):
        self.run_once(Registry(A),Host());self.assertIn('沒有上一個版本',self.fails(Registry(A),Host(),'cmd_rollback'))

    def test_only_one_deployment_at_a_time(self):
        with deploy.locked():self.assertIn('另一個部署',self.fails(Registry(A),Host()))

    def test_old_release_files_are_removed(self):
        for commit in (A,B,C):self.run_once(Registry(commit),Host())
        self.assertEqual(sorted(p.name for p in deploy.HOME.glob('compose-*.yaml')),['compose-sha-bbbbbbb.yaml','compose-sha-ccccccc.yaml'])

    def test_env_copy_is_private(self):
        deploy.HOME.mkdir();source=deploy.HOME.parent/'source.env';source.write_text('POSTGRES_PASSWORD=x\n');source.chmod(0o644)
        self.run_once(None,None,'cmd_sync_env',env_file=str(source))
        self.assertEqual(stat.S_IMODE((deploy.HOME/'.env').stat().st_mode),0o600)

    def test_registry_reads_the_label_of_the_right_architecture(self):
        registry=deploy.Registry('localhost:1/x/');arch={'x86_64':'amd64','aarch64':'arm64'}.get(deploy.platform.machine(),deploy.platform.machine())
        pages={'manifests/dev':{'manifests':[{'digest':'attestation','platform':{'os':'unknown','architecture':'unknown'}},{'digest':'other','platform':{'os':'linux','architecture':'s390x'}},{'digest':'mine','platform':{'os':'linux','architecture':arch}}]},
               'manifests/mine':{'config':{'digest':'cfg'}},'blobs/cfg':{'config':{'Labels':{deploy.REVISION:A}}}}
        registry.get=lambda name,path,accept=None:pages[path]
        self.assertEqual(registry.revision('backend','dev'),A)

    def test_error_names_the_cause_not_the_command(self):
        host=self.saved[1]({**deploy.DEFAULTS,'engine':'sh'})
        with self.assertRaises(deploy.DeployError) as caught:host.run('sh','-c','printf "pulling 10%%\\rContainer api unhealthy\\nError: executing docker-compose --env-file x: exit status 1\\n" >&2; exit 1')
        self.assertIn('api unhealthy',str(caught.exception));self.assertNotIn('--env-file',str(caught.exception))

    def test_the_compose_file_is_read_as_root(self):
        """Images up to 860a3e5 keep it in a folder that only root can enter."""
        host=self.saved[1]({**deploy.DEFAULTS,"engine":"docker"});asked=[]
        host.run=lambda *args,**kw:asked.append(args) or SimpleNamespace(stdout=b"image: ${IMAGE_TAG}")
        self.assertIn("IMAGE_TAG",host.release_compose("x/","sha-1"));self.assertEqual(asked[0][asked[0].index("--user")+1],"0")

    def test_timer_never_contains_secrets(self):
        text=json.dumps({str(k):v for k,v in deploy.timer_files({**deploy.DEFAULTS}).items()})
        self.assertIn('deploy.py',text);self.assertNotIn('PASSWORD',text)


    def test_watch_only_host_never_asks_for_a_release(self):
        deploy.HOME.mkdir();(deploy.HOME/'config.json').write_text('{"channel":"none"}');registry=Registry(A);host=Host()
        self.assertEqual(self.run_once(registry,host),{});self.assertEqual((registry.asked,host.calls),(0,[]))

    def test_one_message_per_failing_version_not_one_every_five_minutes(self):
        host=Host();host.pull=lambda prefix,tag:(_ for _ in ()).throw(deploy.DeployError('no network'));sent=[]
        saved=deploy.tell;self.addCleanup(setattr,deploy,'tell',saved);deploy.tell=lambda text:(sent.append(text),True)[1]
        for _ in range(3):self.fails(Registry(A),host)
        self.assertEqual(len(sent),1);self.fails(Registry(B),host);self.assertEqual(len(sent),2)


class MoveTest(Case):
    """scripts/export.sh packs the folder on the old host; this is `install --from` on the new one."""
    def setUp(self):
        super().setUp();self.root=deploy.HOME.parent;self.folder=self.root/'move';self.folder.mkdir()
        self.env=self.root/'source.env';self.env.write_text('POSTGRES_PASSWORD=secret-value\n')
        (self.folder/'wealth-os.env').write_text(self.env.read_text());(self.folder/'database.dump').write_bytes(b'data');(self.folder/'counts.json').write_text('{"core.users":2,"public.prices":900}')
        saved=(deploy.subprocess.run,deploy.timer_files);self.addCleanup(lambda:(setattr(deploy.subprocess,'run',saved[0]),setattr(deploy,'timer_files',saved[1])))
        deploy.timer_files=lambda config:{self.root/'units/x':'unit'}

    def install(self,**kw):
        deploy.subprocess.run=lambda *a,**k:SimpleNamespace(returncode=0)
        return self.run_once(None,None,'cmd_install',**{'bundle':None,'channel':None,'interval':None,'env_file':None,**kw})

    def test_windows_can_read_the_scripts(self):
        folder=Path(deploy.__file__).resolve().parent/'windows'
        self.assertTrue((folder/'setup.ps1').read_bytes().startswith(b'\xef\xbb\xbf'))  # PowerShell 5.1 reads anything else as ANSI
        self.assertNotIn(b'\r',(folder/'setup.sh').read_bytes())

    def test_an_incomplete_folder_changes_nothing(self):
        (self.folder/'counts.json').unlink()
        with self.assertRaises(deploy.DeployError):self.install(bundle=str(self.folder))
        self.assertEqual(list(deploy.HOME.iterdir()),[])

    def test_the_new_host_starts_with_the_moved_data_once(self):
        self.install(bundle=str(self.folder));host=Host();self.assertNotIn('secret-value',self.output.getvalue())
        self.assertEqual((deploy.HOME/'.env').read_text(),self.env.read_text());self.assertEqual(stat.S_IMODE((deploy.HOME/'restore.dump').stat().st_mode),0o600)
        self.assertEqual(self.run_once(Registry(A),host)['current']['revision'],A)
        self.assertEqual([c for c in host.calls if c[0] in ('restore','backup','up')],[('restore',b'data',{'core.users':2,'public.prices':900}),('up',deploy.tag_of(A))])
        self.assertFalse((deploy.HOME/'restore.dump').exists());self.assertEqual(len(list((deploy.HOME/'backups').glob('*-moved.dump'))),1)
        self.run_once(Registry(B),host);self.assertIn(('backup',deploy.tag_of(B)),host.calls)
        with self.assertRaises(deploy.DeployError):self.install(bundle=str(self.folder))

    def test_installing_again_keeps_the_chosen_channel_and_settings_file(self):
        self.install(channel='none',env_file=str(self.env));self.install()
        config=deploy.load()[0];self.assertEqual((config['channel'],config['interval'],config['env_file']),('none',300,str(self.env.resolve())))


class BackupTest(Case):
    def settings(self,text):deploy.HOME.mkdir(parents=True,exist_ok=True);(deploy.HOME/'.env').write_text(text)

    def test_daily_backups_get_a_private_folder_unless_another_is_named(self):
        self.settings('A=1\nBACKUP_DIR=\n');host=self.saved[1](dict(deploy.DEFAULTS));folder=deploy.HOME/'backups/daily'
        self.assertEqual(host.backup_folder(),{'BACKUP_DIR':str(folder)});self.assertEqual(stat.S_IMODE(folder.stat().st_mode),0o700)
        self.settings('BACKUP_DIR=/mnt/d/backups\n');self.assertEqual(host.backup_folder(),{})

    def test_a_host_without_a_key_makes_one_and_keeps_it(self):
        self.settings('A=1\nBACKUP_ENCRYPTION_KEY=\nB=2\n');host=self.saved[1](dict(deploy.DEFAULTS));release={'prefix':'p/','tag':'t'}
        host.run=lambda *a,**k:SimpleNamespace(stdout=b'# created: now\n# public key: age1x\nAGE-SECRET-KEY-1ABC\n')
        self.assertTrue(host.backup_key(release));self.assertEqual((deploy.HOME/'.env').read_text(),'A=1\nB=2\nBACKUP_ENCRYPTION_KEY=AGE-SECRET-KEY-1ABC\n')
        self.assertFalse(host.backup_key(release));self.assertEqual(stat.S_IMODE((deploy.HOME/'.env').stat().st_mode),0o600)
        source=deploy.HOME/'source.env';source.write_text('A=9\n');self.run_once(None,None,'cmd_sync_env',env_file=str(source))
        self.assertEqual((deploy.setting('A'),deploy.setting('BACKUP_ENCRYPTION_KEY')),('9','AGE-SECRET-KEY-1ABC'));self.assertNotIn('SECRET',self.output.getvalue())

    def test_a_release_without_daily_backups_needs_no_key(self):
        self.settings('A=1\n');host=self.saved[1](dict(deploy.DEFAULTS));host.run=lambda *a,**k:SimpleNamespace(stdout=b'')
        self.assertFalse(host.backup_key({'prefix':'p/','tag':'t'}));self.assertEqual((deploy.HOME/'.env').read_text(),'A=1\n')

    def test_restoring_stops_and_always_starts_the_services(self):
        self.assertIn('自動部署',self.fails(None,Host(),'cmd_restore',file='x'))
        self.run_once(Registry(A),Host());tag=deploy.tag_of(A)
        for name in ('wealth-os.dump.age','unreadable'):
            host=Host()
            if name=='unreadable':self.fails(None,host,'cmd_restore',file=name)
            else:self.run_once(None,host,'cmd_restore',file=name)
            self.assertEqual(host.calls,[('stop',tag),('run',tag,'--no-deps'),('up',tag)])


class WatchTest(unittest.TestCase):
    """The host sends what no container can: "everything is down"."""
    def setUp(self):
        folder=tempfile.TemporaryDirectory();self.addCleanup(folder.cleanup)
        saved=(deploy.HOME,deploy.telegram);self.addCleanup(lambda:(setattr(deploy,'HOME',saved[0]),setattr(deploy,'telegram',saved[1])))
        deploy.HOME=Path(folder.name);self.sent=[];self.up=True
        deploy.telegram=lambda person,text:(self.sent.append((person['chat_id'],text)),self.up)[1]
        self.host=SimpleNamespace(problem=lambda:self.state,recipients=lambda:[{'token':'secret-token','chat_id':'1'}]);self.state=''

    def check(self,problem=''):
        self.state=problem;out=io.StringIO()
        with contextlib.redirect_stdout(out):deploy.watch(self.host)
        self.assertNotIn('secret-token',out.getvalue());return len(self.sent)

    def test_one_message_per_outage_and_one_when_it_is_back(self):
        self.check();self.assertEqual(stat.S_IMODE((deploy.HOME/'alerts.json').stat().st_mode),0o600)
        self.assertEqual([self.check('掛了') for _ in range(4)],[0,1,1,1])
        self.assertIn('掛了',self.sent[0][1]);self.assertEqual([self.check(),self.check()],[2,2]);self.assertIn('已恢復',self.sent[1][1])
        self.assertEqual([self.check('又掛了') for _ in range(2)],[2,3])

    def test_a_single_blip_is_silent(self):
        self.check();self.assertEqual([self.check('慢'),self.check(),self.check('慢'),self.check()],[0,0,0,0])

    def test_unsent_message_is_retried(self):
        self.check();self.up=False;self.check('掛了');self.check('掛了');self.up=True;before=len(self.sent)
        self.assertEqual(self.check('掛了'),before+1);self.assertEqual(self.check('掛了'),before+1)

    def test_nobody_is_told_before_anyone_set_up_a_bot_or_while_muted(self):
        self.host.recipients=lambda:None;self.check();self.assertFalse((deploy.HOME/'alerts.json').exists());self.assertEqual([self.check('掛了') for _ in range(3)],[0,0,0])
        self.host.recipients=lambda:[{'token':'t','chat_id':'1'}];self.check()
        with contextlib.redirect_stdout(io.StringIO()):deploy.cmd_mute(SimpleNamespace(hours=1.0))
        self.assertEqual([self.check('掛了') for _ in range(3)],[0,0,0])


if __name__=='__main__':unittest.main()
