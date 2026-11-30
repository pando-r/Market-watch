"""控制台推送：`mw check` 和本地调试的默认渠道，零配置。"""

from __future__ import annotations

import sys


class ConsoleNotifier:
    name = "console"

    def send(self, subject: str, body: str) -> None:
        line = "=" * 60
        stream = sys.stdout
        stream.write(f"\n{line}\n{subject}\n{line}\n{body}\n{line}\n")
        stream.flush()


class CollectNotifier:
    """测试/预览用：只收集不发送，方便断言。"""

    name = "collect"

    def __init__(self) -> None:
        self.sent: list[tuple[str, str]] = []

    def send(self, subject: str, body: str) -> None:
        self.sent.append((subject, body))
