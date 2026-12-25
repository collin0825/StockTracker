"""The text and the pages of a PDF, within limits. The file goes through a pipe, never over a disk."""
import base64
import json
import logging
import subprocess
import sys
import threading
from pathlib import Path
from . import sheet

log=logging.getLogger(__name__)
CHILD=Path(__file__).with_name('pdf_child.py')
MAX_BYTES=10_000_000
MAX_PAGES=30
SECONDS=30
_one=threading.Semaphore(2)
BROKEN='這個 PDF 打不開，檔案可能不完整。請重新下載一次再試。'
UNSAFE='這台主機目前沒辦法安全地開啟 PDF。請改傳帳單的照片或截圖，並告訴系統管理員。'
HEAVY='這個 PDF 太複雜，沒有讀完。請改傳帳單的照片或截圖。'


class Locked(ValueError):
    """There is a password, and it is none of those that are known."""


def is_pdf(data):return b'%PDF-' in data[:1024]


def _run(data,passwords,render=None):
    if len(data)>MAX_BYTES:raise ValueError(f'檔案太大，請傳 {MAX_BYTES//1_000_000} MB 以內的 PDF。')
    if not is_pdf(data):raise ValueError('這個檔案不是 PDF。')
    asked=json.dumps({'passwords':list(passwords),'render':render,'side':sheet.SIDE,'pages':MAX_PAGES}).encode()+b'\n'
    with _one:
        # The password goes in with the file: arguments and environment of a process can be seen by others.
        try:done=subprocess.run([sys.executable,'-I',str(CHILD)],input=asked+data,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=SECONDS,env={},cwd='/',check=False)
        except subprocess.TimeoutExpired:raise ValueError(HEAVY) from None
    try:answer=json.loads(done.stdout)
    except ValueError:raise ValueError(HEAVY if done.returncode<0 else BROKEN) from None   # ended from outside: a limit, or a crash of the parser
    problem=answer.get('error')
    if problem=='locked':raise Locked('這份 PDF 有密碼。')
    if problem=='long':raise ValueError(f'這個 PDF 有 {answer["pages"]} 頁，最多讀 {MAX_PAGES} 頁。')
    if problem=='open':log.error('A PDF was not opened: the process for it could not be closed off (seccomp)');raise ValueError(UNSAFE)
    if problem:raise ValueError(HEAVY if problem=='heavy' else BROKEN)
    return answer


def text(data,passwords=()):
    """(pages, number of the password that fits or -1). A page is a list of lines, a line a list of [x0, x1, text]."""
    answer=_run(data,passwords);return answer['pages'],answer['password']


def pictures(data,pages,passwords=()):
    """These pages as JPEG."""
    return [base64.b64decode(x) for x in _run(data,passwords,list(pages))['pictures']]
