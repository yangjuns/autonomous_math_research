"""Private OpenAI credential for the institute. Never accept it as a CLI argument."""
import getpass
import os
from pathlib import Path
import re
import resource
import stat
import sys
import tempfile
import warnings

DIRECTORY = Path.home()/'.config/math-research'
FILE = 'astra-office.key'


def validate(raw):
    if not isinstance(raw,str) or not re.fullmatch(r'sk-[a-zA-Z0-9._-]{20,1000}',raw):
        raise ValueError('OpenAI API 密钥格式不匹配')
    return raw


def check(mode, isdir=False):
    kind = stat.S_ISDIR if isdir else stat.S_ISREG
    if not kind(mode.st_mode) or mode.st_uid!=os.getuid() or mode.st_mode&0o077:
        raise PermissionError('仅限用户本人可访问的目录与文件')


def read_key():
    check(DIRECTORY.lstat(),True)
    fd=os.open(DIRECTORY/FILE,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,'rb') as f:
        check(os.fstat(fd))
        return validate(f.read(1025).decode('ascii').strip())


def install(value):
    raw=validate(value).encode('ascii')
    DIRECTORY.mkdir(mode=0o700,parents=True,exist_ok=True)
    check(DIRECTORY.lstat(),True)
    with tempfile.NamedTemporaryFile(dir=DIRECTORY) as temp:
        temp.write(raw)
        temp.flush()
        os.fsync(temp.fileno())
        os.link(temp.name,DIRECTORY/FILE)


def main():
    os.umask(0o077)
    resource.setrlimit(resource.RLIMIT_CORE,(0,0))
    if len(sys.argv)!=1 or not sys.stdin.isatty() or not sys.stderr.isatty():
        raise SystemExit('请在本机 WSL 交互终端直接运行，勿添加参数。')
    print('凭据保存在 WSL 用户私有目录 ~/.config/math-research/astra-office.key，权限 600。')
    print('只供研究所调用 OpenAI 官方 API。当前班次到期后停止付费，凭据保留。')
    with warnings.catch_warnings():
        warnings.simplefilter('error',getpass.GetPassWarning)
        try:
            install(getpass.getpass('请粘贴 OpenAI API Key 并回车，输入不回显。取消请按 Ctrl+C\n').strip())
        except FileExistsError:
            raise SystemExit('已有研究所专用凭据，未覆盖。') from None
        except (EOFError,KeyboardInterrupt,OSError,ValueError,getpass.GetPassWarning):
            raise SystemExit('取消或未能安全保存。请核对终端与密钥格式。') from None
    print('已安全保存。后台服务将检测模型权限及调用状态。')


if __name__=='__main__':
    main()
