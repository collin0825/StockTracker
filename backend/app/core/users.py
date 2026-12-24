"""Account maintenance from the shell (inside the api container):

    python -m app.core.users list
    python -m app.core.users create-admin NAME        # prompts for a password
    python -m app.core.users reset-password NAME      # forced change on next login
    python -m app.core.users unlock NAME

Passwords are read with getpass, or from stdin with --password-stdin; never from argv.
"""
import argparse
import getpass
import sys
from sqlalchemy import select
from ..db import transaction
from .models import User
from . import auth


def read_password(stdin):
    if stdin:return sys.stdin.readline().rstrip('\n')
    first=getpass.getpass('密碼：');second=getpass.getpass('再輸入一次：')
    if first!=second:raise SystemExit('兩次輸入不一致')
    return first


def find(db,name):
    user=db.scalar(select(User).where(User.username==name.strip().lower()))
    if not user:raise SystemExit('找不到帳號 '+name)
    return user


def main(argv=None):
    parser=argparse.ArgumentParser(prog='python -m app.core.users')
    sub=parser.add_subparsers(dest='command',required=True)
    sub.add_parser('list')
    for name in ('create-admin','reset-password','unlock'):
        p=sub.add_parser(name);p.add_argument('username')
        if name!='unlock':p.add_argument('--password-stdin',action='store_true')
    args=parser.parse_args(argv)
    with transaction() as db:
        if args.command=='list':
            for u in db.scalars(select(User).order_by(User.created_at)):
                print(f'{u.username:20} {u.role:7} {"active" if u.active else "disabled":9} last_login={u.last_login_at or "-"}')
            return
        if args.command=='create-admin':
            try:user=auth.create_user(db,args.username,read_password(args.password_stdin),'admin','管理員',must_change=False)
            except ValueError as exc:raise SystemExit(str(exc)) from None
            print(f'已建立管理員 {user.username}');return
        user=find(db,args.username)
        if args.command=='reset-password':
            try:auth.set_password(db,user,read_password(args.password_stdin),must_change=True)
            except ValueError as exc:raise SystemExit(str(exc)) from None
            auth.revoke_sessions(db,user.id);auth.record(db,'password_reset',True,user=user,detail={'by':'cli'})
            print(f'已重設 {user.username} 的密碼，下次登入須變更');return
        user.locked_until=None;user.failed_attempts=0
        print(f'已解除 {user.username} 的鎖定')


if __name__=='__main__':main()
