"""What other processes in the same container can find out about this one."""
import ctypes
import logging
import sys

log=logging.getLogger(__name__)
PR_SET_DUMPABLE=4


def keep_to_itself():
    """Every process here runs as the same user, and that is enough to read the environment and the memory of another
    one: the keys and the database password. Not after this. For the API and the workers, which open files that strangers
    wrote in processes of their own (modules/statements/pdf.py)."""
    if not sys.platform.startswith('linux'):return
    if ctypes.CDLL(None).prctl(PR_SET_DUMPABLE,0,0,0,0):log.warning('The environment of this process stays readable for others of the same user')
