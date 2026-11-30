"""数据源注册表。

新增一个源只需三步：写一个类、在这里注册、在 config 里写名字。
规则层与引擎层完全不需要改 —— 这是分层的目的。
"""

from __future__ import annotations

from .base import NewsProvider, ProviderError, QuoteChain, QuoteProvider
from .eastmoney import EastmoneyProvider
from .news_sina import SinaNewsProvider
from .sina import SinaProvider

QUOTE_PROVIDERS = {
    "eastmoney": EastmoneyProvider,
    "sina": SinaProvider,
}

NEWS_PROVIDERS = {
    "sina": SinaNewsProvider,
}

__all__ = [
    "NEWS_PROVIDERS",
    "QUOTE_PROVIDERS",
    "NewsProvider",
    "ProviderError",
    "QuoteChain",
    "QuoteProvider",
    "available_news_providers",
    "available_quote_providers",
    "build_news_sources",
    "build_quote_chain",
]


def available_quote_providers() -> list[str]:
    return sorted(QUOTE_PROVIDERS)


def available_news_providers() -> list[str]:
    return sorted(NEWS_PROVIDERS)


def build_quote_chain(names: list[str], tz: str = "Asia/Shanghai") -> QuoteChain:
    providers = []
    for name in names:
        factory = QUOTE_PROVIDERS.get(name)
        if factory is None:
            raise ValueError(
                f"未知的行情源 {name!r}，可选：{', '.join(available_quote_providers())}"
            )
        providers.append(factory(tz=tz))
    return QuoteChain(providers)


def build_news_sources(names: list[str]) -> list[NewsProvider]:
    sources = []
    for name in names:
        factory = NEWS_PROVIDERS.get(name)
        if factory is None:
            raise ValueError(
                f"未知的消息源 {name!r}，可选：{', '.join(available_news_providers())}"
            )
        sources.append(factory())
    return sources
