"""数据源接口。

**这是整个项目最该先抽象的东西。** 上游（东财/新浪）都是非官方公开接口，
没有 SLA、随时改字段。把「取数」和「判定」隔开，换源就不用碰规则代码。
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from ..models import NewsItem, Quote


class ProviderError(RuntimeError):
    """取数失败。带上是哪个源、哪个标的，方便日志复盘。"""

    def __init__(self, provider: str, detail: str, *, secid: str = "") -> None:
        self.provider = provider
        self.detail = detail
        self.secid = secid
        where = f"{provider}"
        if secid:
            where += f"/{secid}"
        super().__init__(f"{where}: {detail}")


@runtime_checkable
class QuoteProvider(Protocol):
    """行情源。实现方只负责「把上游字段翻译成 Quote」，不做任何业务判断。"""

    name: str

    def fetch(self, secid: str) -> Quote: ...


@runtime_checkable
class NewsProvider(Protocol):
    """消息源。返回原始条目，关键词过滤交给 engine。"""

    name: str

    def fetch(self, limit: int = 50) -> list[NewsItem]: ...


class QuoteChain:
    """多源降级链：按顺序尝试，成功即返回。

    一个源在本进程内失败过一次就标记为「已坏」不再重试 —— 上游掐连接
    通常是整台机器的连接被拒，继续逐个等重试只会让一轮盯盘从 3 秒变成 30 秒。
    进程本身很短命（cron 每 10 分钟一个新进程），所以这个粗粒度缓存是安全的。
    """

    def __init__(self, providers: list[QuoteProvider]) -> None:
        if not providers:
            raise ValueError("QuoteChain 至少需要一个 provider")
        self._providers = providers
        self._dead: set[str] = set()

    @property
    def names(self) -> list[str]:
        return [p.name for p in self._providers]

    def fetch(self, secid: str) -> Quote:
        errors: list[str] = []
        for p in self._providers:
            if p.name in self._dead:
                continue
            try:
                return p.fetch(secid)
            except ProviderError as exc:
                errors.append(str(exc))
                self._dead.add(p.name)
            except Exception as exc:  # noqa: BLE001 —— 数据源实现千奇百怪，别让它们炸掉主流程
                errors.append(f"{p.name}: {type(exc).__name__}: {exc}")
                self._dead.add(p.name)
        detail = " | ".join(errors) or "所有数据源都已被标记为不可用"
        raise ProviderError("quote-chain", detail, secid=secid)

    def dead_sources(self) -> set[str]:
        return set(self._dead)
