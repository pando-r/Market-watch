"""market-watch：确定性规则的行情盯盘提醒。

设计取舍（三句话）：
1. 不用 LLM —— 定时任务一天跑上百次，走模型既贵又不可审计。
2. 默认不吵 —— 分档 + 冷却 + 每日上限，把信压到个位数。
3. 分层可换 —— 数据源 / 规则 / 推送渠道互不认识，任一层可单独替换。
"""

from importlib.metadata import PackageNotFoundError, version

# 版本号只有一个来源：pyproject.toml。
# 真踩过：这里硬编码 "0.1.0"，而 pyproject 已经升到 0.1.1，
# 于是 `mw --version` 一直显示旧版本，排查问题时白绕一圈。
try:
    __version__ = version("market-watch")
except PackageNotFoundError:  # 未安装（比如直接从源码目录跑）
    __version__ = "0.0.0+unknown"

__all__ = ["__version__"]
