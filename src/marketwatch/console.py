"""终端输出安全层。

Windows 控制台默认是 GBK。任何 `print("✓ 已生成")` 都会抛 UnicodeEncodeError
把整个任务打断 —— 这个坑在原版脚本上真踩过，而且是在计划任务里静默发生的
（没有控制台、没有报错，只是任务莫名其妙不干活）。

两个动作：
1. configure_stdio()：把 stdout/stderr 的 errors 改成 replace。
   **只改 errors 不改 encoding** —— 中文在 GBK 控制台本来能显示，
   强行改 utf-8 反而变乱码；而 ✓ ⚠ 这类字符会被替换成 ? 而不是抛异常。
2. out()：print 的安全包装，极端环境下宁可少几个字也不中断。
"""

from __future__ import annotations

import sys


def configure_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")
        except (AttributeError, OSError, ValueError):
            pass


def out(text: str = "") -> None:
    try:
        print(text)
    except UnicodeEncodeError:
        try:
            print(text.encode("ascii", "replace").decode("ascii"))
        except (OSError, ValueError):
            pass
    except (AttributeError, OSError, ValueError):
        pass  # pythonw 下 stdout 可能是 None
