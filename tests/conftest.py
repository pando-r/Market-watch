import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src"))

import pytest

from marketwatch.models import NewsItem, Quote


def make_quote(
    price: float,
    prev: float,
    *,
    code: str = "588050",
    name: str = "测试ETF",
    high: float | None = None,
    low: float | None = None,
    amount: float = 8e8,
    ts=None,
) -> Quote:
    return Quote(
        code=code,
        name=name,
        price=price,
        prev=prev,
        open=prev,
        high=high if high is not None else max(price, prev),
        low=low if low is not None else min(price, prev),
        amount=amount,
        ts=ts,
    )


@pytest.fixture
def q_factory():
    return make_quote


@pytest.fixture
def news_factory():
    return NewsItem
