"""本地计划任务的包装器：跑之前先从 state 分支拉状态，跑完再推回去。

为什么需要这一步

GitHub Actions 的 state 存在仓库的 `state` 分支上，本地计划任务用的是
磁盘上的 state.json —— 两边互不知情。结果就是同一个告警本地发一次、
云端再发一次，冷却和每日上限（max_mails_per_day）各自独立计算，全部失效。
README 里那句「本地和云端不要同时跑」就是写给这个状况的。

现在两边共用 `state` 分支：本地开跑前 pull（拿回云端发过什么、今天发了
几封），跑完 push（把本地刚发的记录交回去）。云端 workflow 本来就在做
同一件事，于是去重是双向的。

用法（计划任务里）：
    python scripts/sync_run.py run -c config.yaml

`--dry-run` 不发信、不写状态，所以不同步 —— 只多两次网络往返，没意义。
同步失败（断网、没权限）一律降级：告警本身比状态同步重要，
不能让 pull 失败把整轮盯盘拦下来。
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SYNC = ROOT / "scripts" / "sync_state.py"
SYNC_LOG_MAX = 200_000


def _should_sync(argv: list[str]) -> bool:
    """dry-run 不发信不写状态，没必要同步。"""
    return "--dry-run" not in argv


def _config_path(argv: list[str]) -> Path:
    """从参数里找 -c/--config，和 cli.py 的规则保持一致。"""
    for i, arg in enumerate(argv):
        if arg in ("-c", "--config") and i + 1 < len(argv):
            return Path(argv[i + 1]).expanduser().absolute()
    return (Path.cwd() / "config.yaml").absolute()


def _note(text: str, cfg: Path) -> None:
    """计划任务用 pythonw 起，stdout 无处可去 —— 写进 logs/sync.log 才查得到。"""
    print(text, flush=True)
    try:
        log_dir = cfg.parent / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        log = log_dir / "sync.log"
        if log.exists() and log.stat().st_size > SYNC_LOG_MAX:
            log.write_text("", encoding="utf-8")  # 只留最近的，不做滚动备份
        with log.open("a", encoding="utf-8") as fh:
            fh.write(text + "\n")
    except OSError:
        pass  # 写不了日志不是停摆的理由


# 子进程的输出一律按 UTF-8 来。
# 中文 Windows 上 python 的 stdout 被重定向时走 GBK，父进程按 utf-8 解码
# 会在 reader 线程里抛 UnicodeDecodeError、stdout 直接变成 None ——
# 同一个坑在 tests/test_sync_state.py 里已经踩过一次了。
CHILD_ENV = {**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}


def _sync(action: str, state: Path, cfg: Path) -> bool:
    # --repo 不能省：计划任务的 cwd 不是仓库根，git 在里面找不到远端
    cmd = [sys.executable, str(SYNC), action, "--path", str(state), "--repo", str(ROOT)]
    try:
        r = subprocess.run(
            cmd, capture_output=True, text=True, encoding="utf-8",
            errors="replace", env=CHILD_ENV,
        )
    except OSError as exc:
        _note(f"  [{action}] 同步启动失败（忽略）：{exc}", cfg)
        return False
    detail = (r.stdout or r.stderr or "").strip().replace("\n", " / ")
    _note(f"  [{action}] {'ok' if r.returncode == 0 else f'rc={r.returncode}'} {detail}", cfg)
    return r.returncode == 0


def main(argv: list[str]) -> int:
    cfg = _config_path(argv)
    state = cfg.parent / "state.json"
    sync = _should_sync(argv)

    if sync:
        # pull 失败（比如远端还没有 state 分支）就是空状态起步，不该拦下来
        _sync("pull", state, cfg)

    code = subprocess.run(
        [sys.executable, "-m", "marketwatch", *argv], env=CHILD_ENV
    ).returncode

    if sync:
        _sync("push", state, cfg)
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
