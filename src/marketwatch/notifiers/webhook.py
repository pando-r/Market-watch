"""Webhook 推送：一个类覆盖企微/钉钉/飞书/Slack/Discord/Telegram/Bark/ntfy。

这些渠道的差别只有「payload 长什么样」，所以用一个 kind 分支解决，
不为每个平台写一个类 —— 那是过度设计，加新平台反而更慢。
"""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request

from .base import NotifierError

# 单条消息上限，超出会被平台截断或直接 400
MAX_BODY = 3500


def _truncate(text: str, limit: int = MAX_BODY) -> str:
    return text if len(text) <= limit else text[: limit - 20] + "\n…（内容过长已截断）"


class WebhookNotifier:
    name = "webhook"

    def __init__(
        self,
        url: str = "",
        kind: str = "generic",
        token: str = "",
        chat_id: str = "",
        timeout: float = 10.0,
    ) -> None:
        self.kind = (kind or "generic").lower()
        self.timeout = timeout
        self.url = url or self._build_url(token, chat_id)
        if not self.url:
            raise NotifierError(
                f"webhook(kind={self.kind}) 需要 url"
                + ("，或 token（telegram 还需要 chat_id）" if self.kind == "telegram" else "")
            )

    def _build_url(self, token: str, chat_id: str) -> str:
        if self.kind == "telegram" and token:
            self.chat_id = chat_id
            return f"https://api.telegram.org/bot{token}/sendMessage"
        return ""

    # ---------------------------------------------------------------- payload

    def _payload(self, subject: str, body: str) -> tuple[bytes, dict[str, str]]:
        text = _truncate(f"{subject}\n{body}")
        headers = {"Content-Type": "application/json; charset=utf-8"}

        if self.kind in ("wecom", "dingtalk"):
            data = {"msgtype": "text", "text": {"content": text}}
        elif self.kind == "feishu":
            data = {"msg_type": "text", "content": {"text": text}}
        elif self.kind == "slack":
            data = {"text": text}
        elif self.kind == "discord":
            data = {"content": _truncate(text, 1900)}
        elif self.kind == "telegram":
            data = {"chat_id": getattr(self, "chat_id", ""), "text": text}
        elif self.kind == "bark":
            data = {"title": subject, "body": _truncate(body)}
        elif self.kind == "ntfy":
            data = {"topic": "", "title": subject, "message": _truncate(body)}
        elif self.kind == "generic":
            data = {"subject": subject, "body": body}
        else:
            raise NotifierError(
                f"未知的 webhook kind={self.kind!r}，可选："
                "wecom/dingtalk/feishu/slack/discord/telegram/bark/ntfy/generic"
            )
        return json.dumps(data, ensure_ascii=False).encode("utf-8"), headers

    def send(self, subject: str, body: str) -> None:
        payload, headers = self._payload(subject, body)
        if self.kind == "ntfy":
            # ntfy 走纯文本 + Title 头最省事，也能被任意 HTTP 客户端复现
            headers = {"Content-Type": "text/plain; charset=utf-8", "Title": urllib.parse.quote(subject)}
        req = urllib.request.Request(self.url, data=payload, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                resp.read()
        except (urllib.error.URLError, OSError, TimeoutError) as exc:
            raise NotifierError(f"webhook 发送失败：{exc}") from exc
