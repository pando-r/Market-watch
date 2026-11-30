"""状态持久化：一个 JSON 文件。

为什么不上数据库：状态只有「今天发了几封 / 哪些告警已经报过 / 哪些新闻已经看过」，
量级是几十条。SQLite 的部署成本和心智成本都远超收益。
但**必须落盘**，否则每次 cron 都是全新进程，冷却和每日上限全部失效。
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import Any


class State:
    def __init__(self, data: dict[str, Any] | None = None) -> None:
        d = data or {}
        self.date: str = str(d.get("date") or "")
        self.mail_count: int = int(d.get("mail_count") or 0)
        self.alert_sent_at: dict[str, str] = dict(d.get("alert_sent_at") or {})
        self.level_flags: dict[str, bool] = dict(d.get("level_flags") or {})
        self.seen_news: list[str] = list(d.get("seen_news") or [])
        self.news_sent_at: str = str(d.get("news_sent_at") or "")
        self.level_seeded: bool = bool(d.get("level_seeded"))

    # ---------------------------------------------------------------- 序列化

    def to_dict(self) -> dict[str, Any]:
        return {
            "date": self.date,
            "mail_count": self.mail_count,
            "alert_sent_at": self.alert_sent_at,
            "level_flags": self.level_flags,
            "seen_news": self.seen_news[-400:],
            "news_sent_at": self.news_sent_at,
            "level_seeded": self.level_seeded,
        }

    @classmethod
    def load(cls, path: Path) -> State:
        if not path.exists():
            return cls()
        try:
            return cls(json.loads(path.read_text(encoding="utf-8")))
        except (OSError, json.JSONDecodeError):
            # 状态文件坏了不该让盯盘停摆，从空状态继续
            return cls()

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(json.dumps(self.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(path)  # 原子替换，避免写一半被下一次运行读到

    # ---------------------------------------------------------------- 逻辑

    def reset_for(self, day: date) -> bool:
        """跨日重置。seen_news 要保留，否则每天早上把昨天的消息再报一遍。

        返回是否发生了重置（用于决定要不要重新播种关键位）。
        """
        today = day.isoformat()
        if self.date == today:
            return False
        self.date = today
        self.mail_count = 0
        self.alert_sent_at = {}
        self.level_flags = {}
        self.news_sent_at = ""
        self.level_seeded = False
        return True
