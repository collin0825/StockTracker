#!/usr/bin/env python3
"""Points the `latest` images at one version of `main`. The hosts install what `latest` is
(scripts/deploy.py), so this is the moment a version goes live. Nothing is built again.

Run by .github/workflows/deploy.yml when somebody presses the button:
  VERSION=<commit, or empty for the newest on main> python3 scripts/release.py
  ... release.py --check    only look, change nothing
"""
import json
import os
import re
import subprocess
import sys
import urllib.request
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parent))
import deploy
from deploy import IMAGES,PREFIX,DeployError,tag_of

REPOSITORY=os.environ.get('GITHUB_REPOSITORY') or 'collin0825/StockTracker'
MAIN=os.environ.get('MAIN') or 'origin/main'
MIGRATIONS='backend/migrations/versions/'


def git(*args):
    done=subprocess.run(['git',*args],capture_output=True,text=True)
    return done.stdout.strip() if done.returncode==0 else None


def chosen(version):
    """The commit that was asked for. Whatever was typed only reaches git after it looks like a commit."""
    version=version.strip().lower().removeprefix('sha-')
    if not version:return git('rev-parse','--verify',MAIN+'^{commit}')
    if not re.fullmatch(r'[0-9a-f]{7,40}',version):raise DeployError('版本要填 7 到 40 個字的提交編號，例如 860a3e5；留空就是 main 最新的那一版')
    revision=git('rev-parse','--verify','--quiet',version+'^{commit}')
    if not revision:raise DeployError(f'找不到版本 {version}')
    if git('merge-base','--is-ancestor',revision,MAIN) is None:raise DeployError(f'{version} 不在 main 上，要先開 PR 合併')
    return revision


def runs(revision):
    """The check runs of this commit on main, newest first."""
    request=urllib.request.Request(f'https://api.github.com/repos/{REPOSITORY}/actions/workflows/ci.yml/runs?branch=main&event=push&head_sha={revision}',headers={'Accept':'application/vnd.github+json'})
    if os.environ.get('GITHUB_TOKEN'):request.add_unredirected_header('Authorization','Bearer '+os.environ['GITHUB_TOKEN'])
    with urllib.request.urlopen(request,timeout=20,context=deploy.trust()) as r:return json.load(r)['workflow_runs']


def checked(found,tag):
    if not found:raise DeployError(f'{tag} 沒有在 main 上檢查過，不能部署。一次合併好幾個提交時，只有最後一個會檢查')
    if found[0]['status']!='completed':raise DeployError(f'{tag} 還在檢查，等它完成再按一次（約 15 到 20 分鐘）')
    if found[0]['conclusion']!='success':raise DeployError(f'{tag} 的檢查沒有通過，不能部署')


def published(registry,revision):
    """Every image of this commit is there, for the processor of the host."""
    missing=[n for n in IMAGES if registry.revision(n,tag_of(revision))!=revision]
    if missing:raise DeployError(f"{tag_of(revision)} 缺少映像：{'、'.join(missing)}")


def database_fits(revision,live):
    """A version only starts on a database it knows. Migrations never go back, so an older version
    from before a change of the database would stop while starting (backend/app/bootstrap.py)."""
    if not live or live==revision:return
    now,then=[git('ls-tree','-r','--name-only',x,'--',MIGRATIONS) for x in (live,revision)]
    if now is None or then is None:raise DeployError(f'無法比對 {tag_of(revision)} 和目前版本 {tag_of(live)} 的資料庫結構，沒有部署')
    unknown=set(now.split())-set(then.split())
    if unknown:raise DeployError(f'{tag_of(revision)} 比目前的 {tag_of(live)} 舊，而且中間改過資料庫（{len(unknown)} 次），舊程式認不得現在的資料庫。要退回上一版，請在主機執行 deploy.py rollback（見 docs/deploy.md）')


def point(name,tag):
    done=subprocess.run(['docker','buildx','imagetools','create','--tag',f'{PREFIX}{name}:latest',f'{PREFIX}{name}:{tag}'],capture_output=True,text=True)
    if done.returncode:raise DeployError(f'{name} 沒有改成 {tag}：{done.stderr.strip()[-300:]}')


def release(version,registry,look_only=False):
    if os.environ.get('GITHUB_REF','refs/heads/main')!='refs/heads/main':raise DeployError('請在「Use workflow from」選 main 再按一次')
    revision=chosen(version);tag=tag_of(revision);checked(runs(revision),tag);published(registry,revision)
    live=registry.revision('backend','latest');database_fits(revision,live)
    if look_only:return f'{tag} 可以部署（目前是 {tag_of(live) if live else "沒有"}）。只檢查，沒有更動'
    # `backend` last: it is the one the hosts look at, and then everything else is already right.
    for name in sorted(IMAGES,key=lambda n:n=='backend'):point(name,tag)
    wrong=[n for n in IMAGES if registry.revision(n,'latest')!=revision]
    if wrong:raise DeployError(f"改完後再讀一次，這些映像不是 {tag}：{'、'.join(wrong)}")
    if live==revision:return f'{tag} 本來就是要部署的版本，主機不會再更新一次'
    return f'已選定 {tag}（原本是 {tag_of(live) if live else "沒有"}）。主機約 5 分鐘內會先備份再更新，成功或失敗都會由告警 bot 通知'


def main():
    summary=os.environ.get('GITHUB_STEP_SUMMARY')
    try:text,failed=release(os.environ.get('VERSION',''),deploy.Registry(PREFIX,'x86_64'),'--check' in sys.argv[1:]),False
    except (DeployError,OSError,ValueError,KeyError) as exc:text,failed=str(exc) if isinstance(exc,DeployError) else f'無法完成檢查：{type(exc).__name__}',True
    if summary:
        with open(summary,'a') as out:out.write(('### 沒有部署\n\n' if failed else '### 完成\n\n')+text+'\n')
    print(('::error::' if failed and summary else '')+text.replace('\n',' '))
    return int(failed)


if __name__=='__main__':raise SystemExit(main())
