"""HTTP 抓取：带重试、带 UA、自动猜编码。

**这个模块存在的唯一理由是踩过一个坑**：
东方财富的公开接口会直接掐连接，抛出 http.client.RemoteDisconnected。
它不是 urllib.error.URLError 的子类，所以只 catch URLError 的代码会被穿透，
在无控制台的计划任务里静默失败、日志一个字都不留。见 tests/test_http.py。
"""

from __future__ import annotations

import http.client
import time
import urllib.error
import urllib.request

DEFAULT_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) market-watch/0.1"

# 这些异常都表示「这次请求没成」，可以重试
TRANSIENT_ERRORS = (
    urllib.error.URLError,
    http.client.HTTPException,
    ConnectionError,
    OSError,
    TimeoutError,
)


def http_get(
    url: str,
    *,
    referer: str = "",
    timeout: float = 12.0,
    tries: int = 3,
    ua: str = DEFAULT_UA,
) -> str:
    """GET 并解码。失败按 2s/4s 退避重试，仍失败则抛最后一个异常。"""
    if tries < 1:
        raise ValueError("tries 必须 >= 1")
    last: BaseException | None = None
    for i in range(tries):
        try:
            req = urllib.request.Request(url)
            req.add_header("User-Agent", ua)
            if referer:
                req.add_header("Referer", referer)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read()
            return _decode(raw)
        except TRANSIENT_ERRORS as exc:
            last = exc
            if i + 1 < tries:
                time.sleep(2.0 * (i + 1))
    raise last  # type: ignore[misc]


def _decode(raw: bytes) -> str:
    for enc in ("utf-8", "gbk"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", "replace")
