"""命令行入口。

    mw init        生成一份 config.yaml
    mw check       拉一次行情 + 跑规则 + 打印（不发信、不写状态）
    mw run         常规盯盘（cron 调这个，非交易时段静默退出）
    mw summary     强制发一封当日总结
    mw premarket   盘前简报（只发新消息）
    mw test        发一封测试消息，验证推送通道
"""

from __future__ import annotations

import argparse
import logging
import os
import shutil
import sys
import traceback
from logging.handlers import RotatingFileHandler
from pathlib import Path

from . import __version__
from .clock import now as clock_now
from .config import ConfigError, load_config
from .console import configure_stdio, out
from .engine import Watcher
from .lock import LockBusy, exclusive
from .render import MODE_PREMARKET, MODE_RUN, MODE_SUMMARY, MODE_TEST

DEFAULT_CONFIG = "config.yaml"
EXAMPLE_NAME = "config.example.yaml"
LOG_MAX_BYTES = 1_000_000
LOG_BACKUPS = 2

log = logging.getLogger("marketwatch")


# ---------------------------------------------------------------- 日志


def setup_logging(config_path: Path, verbose: bool, quiet_console: bool = False) -> None:
    """控制台 + 滚动文件双写。

    计划任务用 pythonw 跑时没有控制台，文件日志就是唯一的复盘依据，
    所以文件永远要有；控制台只在交互使用时才加。
    """
    root = logging.getLogger("marketwatch")
    root.setLevel(logging.DEBUG if verbose else logging.INFO)
    root.handlers.clear()

    fmt = logging.Formatter("[%(asctime)s] %(levelname)s %(message)s", "%Y-%m-%d %H:%M:%S")

    log_dir = config_path.parent / "logs"
    try:
        log_dir.mkdir(parents=True, exist_ok=True)
        fh = RotatingFileHandler(
            log_dir / "market-watch.log",
            maxBytes=LOG_MAX_BYTES,
            backupCount=LOG_BACKUPS,
            encoding="utf-8",
        )
        fh.setFormatter(fmt)
        root.addHandler(fh)
    except OSError:
        pass  # 没权限写文件也不该让盯盘停摆

    if not quiet_console:
        sh = logging.StreamHandler(sys.stderr)
        sh.setFormatter(fmt)
        root.addHandler(sh)


# ---------------------------------------------------------------- 子命令


def cmd_init(args: argparse.Namespace) -> int:
    target = Path(args.config).expanduser()
    if target.exists() and not args.force:
        out(f"✗ {target} 已存在。想覆盖请加 --force")
        return 1
    source = Path(__file__).resolve().parents[2] / EXAMPLE_NAME
    if not source.exists():  # 安装后 example 可能在包目录或 cwd
        source = Path.cwd() / EXAMPLE_NAME
    if not source.exists():
        out(f"✗ 找不到 {EXAMPLE_NAME}，请从仓库手动复制")
        return 1
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, target)
    out(f"✓ 已生成 {target}")
    out("  下一步：编辑 watch / rules / notifiers，然后跑 `mw check`")
    return 0


def cmd_check(args: argparse.Namespace, cfg_path: Path) -> int:
    # check 不发消息：推送渠道配错、密码环境变量没设都不该拦住体检，
    # 否则「刚 setx 完但当前 shell 还没继承」就会让人连行情都看不到。
    cfg = load_config(cfg_path, tolerant_env=True)
    watcher = Watcher(cfg, dry=True, tolerant_notifiers=True)
    return watcher.check()


def cmd_send(args: argparse.Namespace, cfg_path: Path, mode: str) -> int:
    if args.dry_run:
        # 预览不发信、不写状态，加锁只会挡住正常使用
        return _send(args, cfg_path, mode)

    # 计划任务在电脑休眠唤醒后会同时补跑（premarket 和 run 撞在一起会把
    # 同一批消息发两遍，mail_count 还只记一封）。用文件锁串行化整轮，
    # 后到的直接跳过，等下一轮。
    lock_path = cfg_path.parent / ".marketwatch.lock"
    try:
        with exclusive(lock_path):
            return _send(args, cfg_path, mode)
    except LockBusy:
        log.info("上一轮还在跑，本轮跳过（锁：%s）", lock_path)
        return 0
    except OSError as exc:
        # 锁文件都建不了（目录只读等）不该让盯盘停摆：照常跑，只是没互斥
        log.warning("拿不到运行锁（%s），本轮照常执行：%s", lock_path, exc)
        return _send(args, cfg_path, mode)


def _send(args: argparse.Namespace, cfg_path: Path, mode: str) -> int:
    cfg = load_config(cfg_path)
    now = clock_now(cfg.market.tz) if not args.at else _parse_at(args.at, cfg.market.tz)
    watcher = Watcher(cfg, dry=args.dry_run, now=now)
    return watcher.run(mode)


def _parse_at(text: str, tz: str):
    """--at "2026-11-30 14:25"：手动模拟某个时间点，方便回放测试。"""

    from .clock import parse_ts

    ts = parse_ts(text, tz)
    if ts is None:
        raise ConfigError(f"--at 需要 'YYYY-MM-DD HH:MM' 格式，收到 {text!r}")
    return ts


# ---------------------------------------------------------------- main


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="mw",
        description="确定性规则的行情盯盘提醒：涨跌分档 / ETF 溢价偏离 / 关键位突破",
    )
    p.add_argument("--version", action="version", version=f"market-watch {__version__}")
    p.add_argument("-c", "--config", default=os.environ.get("MW_CONFIG", DEFAULT_CONFIG),
                   help="配置文件路径（默认 ./config.yaml，或环境变量 MW_CONFIG）")
    p.add_argument("-v", "--verbose", action="store_true", help="打印 DEBUG 日志")
    p.add_argument("--dry-run", action="store_true", help="只打印不推送")
    p.add_argument("--at", default="", help="模拟指定时间点，如 '2026-11-30 14:25'")

    # 子命令也接受同样这些参数，这样 `mw init -c x.yaml` 和 `mw -c x.yaml init` 都能用。
    # default=SUPPRESS 保证子命令没写的时候不会把顶层解析出来的值冲掉。
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("-c", "--config", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    common.add_argument("-v", "--verbose", action="store_true", default=argparse.SUPPRESS,
                        help=argparse.SUPPRESS)
    common.add_argument("--dry-run", action="store_true", default=argparse.SUPPRESS,
                        help=argparse.SUPPRESS)
    common.add_argument("--at", default=argparse.SUPPRESS, help=argparse.SUPPRESS)

    sub = p.add_subparsers(dest="command")

    init = sub.add_parser("init", parents=[common], help="生成 config.yaml")
    init.add_argument("--force", action="store_true", help="已存在时覆盖")
    init.set_defaults(func="init")

    sub.add_parser("check", parents=[common], help="体检：拉数 + 跑规则 + 打印，不发信").set_defaults(func="check")
    sub.add_parser("run", parents=[common], help="常规盯盘（cron 用这个）").set_defaults(func="run")
    sub.add_parser("summary", parents=[common], help="发一封当日收盘总结").set_defaults(func="summary")
    sub.add_parser("premarket", parents=[common], help="盘前简报（只发新消息）").set_defaults(func="premarket")
    sub.add_parser("test", parents=[common], help="发一封测试消息，验证推送通道").set_defaults(func="test")
    return p


def main(argv: list[str] | None = None) -> int:
    configure_stdio()  # 必须在任何 print 之前
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "func", None):
        parser.print_help()
        return 0

    cfg_path = Path(args.config).expanduser()
    setup_logging(cfg_path, args.verbose, quiet_console=(args.command == "check"))

    try:
        if args.func == "init":
            return cmd_init(args)
        if not cfg_path.exists():
            out(f"✗ 找不到配置文件 {cfg_path}，先跑 `mw init`")
            return 1
        if args.func == "check":
            return cmd_check(args, cfg_path)
        mode = {
            "run": MODE_RUN,
            "summary": MODE_SUMMARY,
            "premarket": MODE_PREMARKET,
            "test": MODE_TEST,
        }[args.func]
        return cmd_send(args, cfg_path, mode)
    except ConfigError as exc:
        out(f"✗ 配置错误：{exc}")
        return 1
    except SystemExit:
        raise  # argparse 的 --help / 参数错误，交给上层原样处理
    except KeyboardInterrupt:
        return 130
    except BaseException as exc:  # noqa: BLE001
        # 计划任务没有控制台：异常必须进日志，否则静默失败、无从复盘
        log.error("未捕获异常，任务中断：%s: %s", type(exc).__name__, exc)
        log.error("堆栈：\n%s", traceback.format_exc())
        out(f"✗ {type(exc).__name__}: {exc}（详情见日志）")
        return 2


def safe_main() -> int:
    """entry point 用：保证任何异常都返回码而不是抛栈。"""
    try:
        return main()
    except SystemExit as exc:  # argparse 正常退出
        return int(exc.code or 0)
    except BaseException:  # noqa: BLE001 —— 兜住 main 里没覆盖到的极早期异常
        traceback.print_exc()
        return 2


if __name__ == "__main__":
    sys.exit(safe_main())
