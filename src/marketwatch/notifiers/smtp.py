"""SMTP 推送（QQ/163/Gmail 都适用）。

安全设计：密码一律走环境变量（配置里写 ${MW_SMTP_PASSWORD}）。
开源项目的 config.yaml 会被贴进 issue，硬编码密码必然泄露。
"""

from __future__ import annotations

import smtplib
import ssl
from email.message import EmailMessage

from .base import NotifierError


class SmtpNotifier:
    name = "smtp"

    def __init__(
        self,
        host: str,
        user: str,
        password: str,
        port: int = 465,
        to: str | list[str] | None = None,
        sender_name: str = "market-watch",
        starttls: bool | None = None,
        timeout: float = 15.0,
    ) -> None:
        if not (host and user and password):
            raise NotifierError("smtp 需要 host / user / password 三项")
        self.host = host
        self.port = int(port)
        self.user = user
        self.password = password
        self.to = to or user
        self.sender_name = sender_name
        self.timeout = timeout
        # 465 是隐式 SSL，587 是 STARTTLS，其他端口就让用户显式指定
        self.starttls = (self.port != 465) if starttls is None else bool(starttls)

    @property
    def recipients(self) -> list[str]:
        return self.to if isinstance(self.to, list) else [self.to]

    def send(self, subject: str, body: str) -> None:
        msg = EmailMessage()
        msg["From"] = f"{self.sender_name} <{self.user}>"
        msg["To"] = ", ".join(self.recipients)
        msg["Subject"] = subject
        msg.set_content(body, charset="utf-8")

        try:
            ctx = ssl.create_default_context()
            if self.starttls:
                with smtplib.SMTP(self.host, self.port, timeout=self.timeout) as s:
                    s.starttls(context=ctx)
                    s.login(self.user, self.password)
                    s.send_message(msg)
            else:
                with smtplib.SMTP_SSL(self.host, self.port, timeout=self.timeout, context=ctx) as s:
                    s.login(self.user, self.password)
                    s.send_message(msg)
        except (smtplib.SMTPException, OSError) as exc:
            raise NotifierError(f"smtp 发送失败：{exc}") from exc
