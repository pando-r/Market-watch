"""版本号必须与 pyproject.toml 一致。

真踩过：__init__.py 里硬编码 "0.1.0"，pyproject 已经升到 0.1.1，
`mw --version` 一直显示旧版本 —— 排查问题时对着错的版本号绕圈。
现在 __init__ 从包元数据读，pyproject 是唯一来源。
"""

from __future__ import annotations

import pathlib

# tomllib 是 Python 3.11 才进标准库。CI 矩阵含 3.10，靠 tomli 兜底。
try:
    import tomllib
except ModuleNotFoundError:  # pragma: no cover - 只有 3.10 走这里
    import tomli as tomllib

import marketwatch

ROOT = pathlib.Path(__file__).resolve().parents[1]


def test_version_matches_pyproject():
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    expected = pyproject["project"]["version"]
    assert marketwatch.__version__ == expected, (
        f"__version__={marketwatch.__version__} 与 pyproject={expected} 不一致。"
        " 不要在代码里硬编码版本号。"
    )


def test_version_is_not_hardcoded_in_package():
    """防止有人又把版本号写回 __init__.py。"""
    text = (ROOT / "src" / "marketwatch" / "__init__.py").read_text(encoding="utf-8")
    assert 'version("market-watch")' in text, "应从包元数据读取版本号"
