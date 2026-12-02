"""运行锁单测：同一进程第二次加锁必须失败，释放后能再加。"""

from __future__ import annotations

from pathlib import Path

import pytest

from marketwatch.lock import LockBusy, exclusive


def test_second_acquire_is_busy(tmp_path: Path) -> None:
    p = tmp_path / "x.lock"
    with exclusive(p):
        with pytest.raises(LockBusy):
            with exclusive(p):
                pass


def test_release_allows_reacquire(tmp_path: Path) -> None:
    p = tmp_path / "x.lock"
    with exclusive(p):
        pass
    with exclusive(p):
        pass


def test_creates_parent_dir(tmp_path: Path) -> None:
    p = tmp_path / "nested" / "x.lock"
    with exclusive(p):
        assert p.exists()
