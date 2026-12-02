"""跨进程单实例锁。

为什么需要：Windows 计划任务在电脑休眠/关机后会「补跑」。唤醒瞬间
premarket（9:05 漏跑）和 run（10:35 漏跑）会同时启动，两个进程各自
读到同一份 state.json、各自发出同一批消息 —— 结果是重复发信，而且
mail_count 只加了一次。用操作系统文件锁把整轮串行化，后到的直接跳过。

为什么不用「.lock 文件存在即视为运行中」：进程被杀/崩溃会留下 stale
lock，第二天整条线静默失效。文件锁由内核在进程退出时自动释放。
"""

from __future__ import annotations

import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path


class LockBusy(RuntimeError):
    """另一轮正在跑（锁被占用）。"""


@contextmanager
def exclusive(path: Path) -> Iterator[None]:
    """非阻塞地独占 path：拿不到就抛 LockBusy，绝不排队等待。

    不等待是有意的：盯盘任务是 10 分钟一轮，等下去只会让两轮叠着跑。
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    f = open(path, "a+b")
    try:
        if path.stat().st_size == 0:
            f.write(b"\0")
            f.flush()
        try:
            if sys.platform == "win32":
                import msvcrt

                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise LockBusy(str(path)) from None
        try:
            yield
        finally:
            try:
                if sys.platform == "win32":
                    import msvcrt

                    f.seek(0)
                    msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(f.fileno(), fcntl.LOCK_UN)
            except OSError:
                pass  # 进程即将退出时解锁失败无所谓，内核会收尾
    finally:
        f.close()
