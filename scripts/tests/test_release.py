"""Which versions the deploy button accepts, in a real git repository; GitHub, the registry and docker are fakes."""
import io
import contextlib
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import importlib.util
spec=importlib.util.spec_from_file_location('release',Path(__file__).resolve().parents[1]/'release.py')
release=importlib.util.module_from_spec(spec);spec.loader.exec_module(release)
PASSED=[{'status':'completed','conclusion':'success'}]


class Registry:
    def __init__(self,published,live=None,missing=()):self.published=published;self.latest=dict.fromkeys(release.IMAGES,live);self.missing=missing
    def revision(self,name,tag):
        if tag=='latest':return self.latest[name]
        return next((r for r in self.published if release.tag_of(r)==tag and name not in self.missing),None)


class ReleaseTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        """main: old -> migrated -> newest; aside: a branch nobody merged."""
        folder=tempfile.TemporaryDirectory();cls.addClassCleanup(folder.cleanup);cls.folder=folder.name;cls.addClassCleanup(os.chdir,os.getcwd());os.chdir(cls.folder)
        cls.git('init','-q','-b','main');cls.old=cls.commit('backend/migrations/versions/a_first.py');cls.migrated=cls.commit('backend/migrations/versions/b_second.py');cls.newest=cls.commit('page.txt')
        cls.git('checkout','-q','-b','aside',cls.old);cls.aside=cls.commit('other.txt')

    @classmethod
    def git(cls,*args):return subprocess.run(['git','-c','user.name=t','-c','user.email=t@example.com','-c','commit.gpgsign=false',*args],check=True,capture_output=True,text=True).stdout.strip()

    @classmethod
    def commit(cls,path):
        file=Path(cls.folder)/path;file.parent.mkdir(parents=True,exist_ok=True);file.write_text('x');cls.git('add','-A');cls.git('commit','-qm',path);return cls.git('rev-parse','HEAD')

    def press(self,version='',live=None,runs=PASSED,missing=(),look_only=False,**env):
        """What the button does: (what it says, the images it moved in order)."""
        registry=Registry([self.old,self.migrated,self.newest,self.aside],live,missing);moved=[]
        def point(name,tag):moved.append(name);registry.latest[name]=next(r for r in registry.published if release.tag_of(r)==tag)
        with mock.patch.multiple(release,MAIN='main',runs=lambda revision:runs,point=point),mock.patch.dict(os.environ,{'GITHUB_REF':'refs/heads/main',**env}):
            try:return release.release(version,registry,look_only),moved
            except release.DeployError as exc:self.assertEqual(moved,[],'nothing may have changed');return 'STOP '+str(exc),moved

    def test_empty_is_the_newest_on_main_and_backend_comes_last(self):
        said,moved=self.press(live=self.old);self.assertIn(self.newest[:7],said);self.assertIn(self.old[:7],said)
        self.assertEqual(sorted(moved),sorted(release.IMAGES));self.assertEqual(moved[-1],'backend')

    def test_a_version_can_be_typed_short_long_or_as_its_image_tag(self):
        for text in (self.migrated[:7],self.migrated,' sha-'+self.migrated[:7]+' ',self.migrated[:7].upper()):self.assertIn(self.migrated[:7],self.press(text)[0])

    def test_what_is_no_version_never_reaches_a_command(self):
        for text in ('main','--all','abc','$(touch x)','; rm -rf /','860a3e5\nx','HEAD~1'):
            with mock.patch.object(release.subprocess,'run',side_effect=AssertionError('asked git')):self.assertIn('STOP',self.press(text)[0])

    def test_unknown_or_unmerged_versions_stop(self):
        self.assertIn('找不到',self.press('0'*40)[0]);self.assertIn('不在 main',self.press(self.aside)[0])

    def test_only_a_version_whose_checks_passed(self):
        self.assertIn('沒有在 main 上檢查過',self.press(runs=[])[0])
        self.assertIn('還在檢查',self.press(runs=[{'status':'in_progress','conclusion':None}])[0])
        self.assertIn('沒有通過',self.press(runs=[{'status':'completed','conclusion':'failure'}]+PASSED)[0])

    def test_a_missing_image_stops_before_anything_moves(self):
        said,_=self.press(missing=('web','grafana'));self.assertIn('缺少映像',said);self.assertIn('web',said);self.assertIn('grafana',said)

    def test_going_back_only_when_the_old_version_knows_the_database(self):
        self.assertIn('已選定',self.press(self.migrated,live=self.newest)[0])
        said,_=self.press(self.old,live=self.newest);self.assertIn('STOP',said);self.assertIn('改過資料庫',said);self.assertIn('rollback',said)

    def test_a_live_version_git_does_not_know_stops(self):self.assertIn('無法比對',self.press(live='f'*40)[0])

    def test_only_from_main_and_looking_changes_nothing(self):
        self.assertIn('選 main',self.press(GITHUB_REF='refs/heads/aside')[0])
        said,moved=self.press(live=self.old,look_only=True);self.assertIn('可以部署',said);self.assertEqual(moved,[])

    def test_a_failure_ends_the_job_and_is_written_where_it_is_seen(self):
        summary=Path(self.folder).parent/(Path(self.folder).name+'-summary');self.addCleanup(lambda:summary.unlink(missing_ok=True));out=io.StringIO()
        with mock.patch.dict(os.environ,{'VERSION':'nonsense','GITHUB_STEP_SUMMARY':str(summary),'GITHUB_REF':'refs/heads/main'}),mock.patch.object(release.sys,'argv',['release.py']),contextlib.redirect_stdout(out):self.assertEqual(release.main(),1)
        self.assertIn('沒有部署',summary.read_text());self.assertTrue(out.getvalue().startswith('::error::'))


if __name__=='__main__':unittest.main()
