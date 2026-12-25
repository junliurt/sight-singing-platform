# -*- coding: utf-8 -*-
"""
几份文件一起改：要么全改成，要么全退回进去时的样子（10-30，第 21 讲"事务"）。

以前每个重算脚本都自己写一遍"先备份、出错拷回去"（重算_20261028、颤音重算_20261030、重写点评_20261028……）。以后这样写：

    import txn
    with txn.files(d, ("notes.csv", "report.md", "curve.json"), bak="_bak-20261101-xxx", check=lambda: ...):
        ...改这几个文件...

- 进去时：把这几个文件拷进结果文件夹里的 bak 文件夹（长期备份，那里已经有的不覆盖：同一个脚本跑第二遍，
  备份的还是最早的原样），再在内存里记下进去时的内容。
- 里面出错，或者 check() 说不对：几个文件全部换回进去时的内容（一个一个先写临时文件再换上，不会留下半截文件）；
  原来没有、这次新写出来的，挪进 bak 文件夹改名 <文件名>.failed-<时间>（不删，留着查原因）。然后把错误照样抛出去。
- 备份一直留着（不永久删除）。

只管一个结果文件夹里的几个小文件（几十到几百 KB）；录音这种大文件别放进来。
"""
import contextlib
import os
import shutil
import time


class CheckFailed(RuntimeError):
    """check() 说改出来的不对"""


def _put(path, data):
    tmp = path + ".txn-tmp"
    with open(tmp, "wb") as fh:
        fh.write(data)
    os.replace(tmp, path)


@contextlib.contextmanager
def files(d, names, bak, check=None):
    b = os.path.join(d, bak)
    os.makedirs(b, exist_ok=True)
    before = {}                                              # {文件名: 进去时的内容；原来没有是 None}
    for f in names:
        p = os.path.join(d, f)
        if os.path.exists(p):
            if not os.path.exists(os.path.join(b, f)):
                os.makedirs(os.path.dirname(os.path.join(b, f)), exist_ok=True)
                shutil.copy2(p, os.path.join(b, f))
            with open(p, "rb") as fh:
                before[f] = fh.read()
        else:
            before[f] = None
    try:
        yield b
        if check is not None and not check():
            raise CheckFailed("改出来的没通过检查，已经全部换回原样")
    except BaseException:
        stamp = time.strftime("%Y%m%d-%H%M%S")
        for f, data in before.items():
            p = os.path.join(d, f)
            if data is not None:
                _put(p, data)
            elif os.path.exists(p):
                q = os.path.join(b, f"{f}.failed-{stamp}")
                os.makedirs(os.path.dirname(q), exist_ok=True)
                os.replace(p, q)
        raise
