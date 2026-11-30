"""引擎：取数 → 判定 → 限流 → 渲染 → 推送 → 落状态。

这是唯一知道「全流程」的模块。规则、数据源、推送渠道都不互相认识，
所以任何一层都能单独替换、单独测试。
"""

from __future__ import annotations

import logging
from collections.abc import Iterator
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from . import clock, render
from .config import Config, ConfigError
from .console import out
from .models import Alert, NewsItem
from .news import filter_news
from .notifiers import NotifierError, build_notifiers
from .providers import ProviderError, build_news_sources, build_quote_chain
from .render import MODE_PREMARKET, MODE_RUN, MODE_SUMMARY, MODE_TEST, TargetReport
from .rules import RuleContext, build_rules, namespace
from .state import State

log = logging.getLogger("marketwatch")

EXIT_OK = 0
EXIT_PROVIDER_FAIL = 1


class ScopedFlags:
    """给单个标的用的 flags 视图，读写自动加 "<secid>:" 前缀。

    这样一来 LevelBreakRule 里那句 ctx.flags["up1.45"] 在多标的场景下
    自动变成 "1.588050:up1.45"，不需要规则自己知道有多个标的。
    """

    def __init__(self, store: dict[str, Any], prefix: str) -> None:
        self._store = store
        self._prefix = prefix

    def _k(self, key: str) -> str:
        return f"{self._prefix}:{key}"

    def get(self, key: str, default: Any = None) -> Any:
        return self._store.get(self._k(key), default)

    def __getitem__(self, key: str) -> Any:
        return self._store[self._k(key)]

    def __setitem__(self, key: str, value: Any) -> None:
        self._store[self._k(key)] = value

    def __contains__(self, key: str) -> bool:
        return self._k(key) in self._store

    def __iter__(self) -> Iterator[str]:
        return iter(self._store)

    def __len__(self) -> int:
        return len(self._store)


class Watcher:
    def __init__(
        self,
        cfg: Config,
        *,
        state_path: Path | None = None,
        dry: bool = False,
        now: datetime | None = None,
        tolerant_notifiers: bool = False,
    ) -> None:
        self.cfg = cfg
        self.dry = dry
        self.now = now or clock.now(cfg.market.tz)
        base = Path(cfg.path).parent if cfg.path else Path.cwd()
        self.state_path = state_path or (base / "state.json")

        self.quote_chain = build_quote_chain(cfg.quote_providers, cfg.market.tz)
        self.news_sources = build_news_sources(cfg.news_providers) if cfg.news.enabled else []
        self.rules = build_rules(cfg)
        self.notifier_error = ""
        try:
            self.notifiers = build_notifiers(cfg)
        except ConfigError as exc:
            # `mw check` 不发消息，所以推送渠道配错不该拦住体检 —— 记下来照常输出。
            # 但真正要发消息时（run/test/...）必须硬失败，否则就是「以为配好了」。
            if not tolerant_notifiers:
                raise
            self.notifiers = []
            self.notifier_error = str(exc)
        self.state = State.load(self.state_path)

    # ---------------------------------------------------------------- 时段

    @property
    def phase(self) -> str:
        return clock.trading_phase(self.now, self.cfg.market.sessions, self.cfg.market.premarket)

    # ---------------------------------------------------------------- 取数

    def collect(self) -> tuple[list[TargetReport], bool]:
        """拉所有标的。返回 (报告列表, 是否全部为当日行情)。

        单个标的失败不影响其他标的；全军覆没才抛 ProviderError。
        """
        reports: list[TargetReport] = []
        fresh_flags: list[bool] = []
        errors: list[str] = []

        for target in self.cfg.targets:
            try:
                quote = self.quote_chain.fetch(target.secid)
            except ProviderError as exc:
                errors.append(str(exc))
                log.error("行情拉取失败：%s", exc)
                continue

            index_quote = None
            if target.benchmark:
                try:
                    index_quote = self.quote_chain.fetch(target.benchmark)
                except ProviderError as exc:
                    log.warning("对标指数拉取失败（不影响告警）：%s", exc)

            peers = []
            for peer_secid in target.peers:
                try:
                    peers.append(self.quote_chain.fetch(peer_secid))
                except ProviderError as exc:
                    log.warning("对比标的拉取失败：%s", exc)

            reports.append(
                TargetReport(
                    target=target, quote=quote, index_quote=index_quote, peers=peers
                )
            )
            fresh_flags.append(quote.fresh_on(self.now.date()))

        if not reports:
            raise ProviderError("engine", "；".join(errors) or "没有配置任何标的")

        if self.quote_chain.dead_sources():
            log.info("本轮不可用的行情源：%s", sorted(self.quote_chain.dead_sources()))
        return reports, all(fresh_flags)

    # ---------------------------------------------------------------- 判定

    def evaluate(self, reports: list[TargetReport]) -> None:
        """就地填充每个 report 的 alerts。非当日数据一律不判涨跌幅。"""
        seeded = self.state.level_seeded
        for report in reports:
            if not report.quote.fresh_on(self.now.date()):
                log.info("%s 行情非当日（%s），跳过规则判定", report.quote.code, report.quote.ts)
                continue

            ctx = RuleContext(
                quote=report.quote,
                now=self.now,
                index_quote=report.index_quote,
                peers=report.peers,
                flags=ScopedFlags(self.state.level_flags, report.target.secid),
                target_name=report.target.name,
            )
            if not seeded:
                for rule in self.rules:
                    seed = getattr(rule, "seed", None)
                    if callable(seed):
                        seed(ctx)

            for rule in self.rules:
                try:
                    alerts = rule.evaluate(ctx)
                except Exception as exc:  # noqa: BLE001 —— 一条规则炸了不该拖垮整轮
                    log.error("规则 %s 执行失败：%s", getattr(rule, "name", rule), exc)
                    continue
                report.alerts.extend(namespace(alerts, report.target.secid))

            seeded = True

        if seeded:
            self.state.level_seeded = True

        self._apply_cooldown(reports)

    def _apply_cooldown(self, reports: list[TargetReport]) -> None:
        minutes = self.cfg.limits.cooldown_minutes
        if minutes <= 0:
            return
        for report in reports:
            kept: list[Alert] = []
            for alert in report.alerts:
                last = self.state.alert_sent_at.get(alert.key)
                if last:
                    try:
                        if self.now - datetime.fromisoformat(last) < timedelta(minutes=minutes):
                            log.info("冷却中，跳过 %s（上次 %s）", alert.key, last)
                            continue
                    except ValueError:
                        pass
                kept.append(alert)
            report.alerts = kept

    # ---------------------------------------------------------------- 消息面

    def collect_news(self, mode: str, has_alerts: bool) -> list[NewsItem]:
        if not self.cfg.news.enabled or not self.news_sources:
            return []
        if mode not in (MODE_RUN, MODE_PREMARKET, MODE_SUMMARY):
            return []

        items: list[NewsItem] = []
        for source in self.news_sources:
            try:
                items = source.fetch(limit=50)
                break
            except ProviderError as exc:
                log.warning("消息源失败：%s", exc)
        if not items:
            return []

        hits, seen = filter_news(
            items,
            keywords=self.cfg.news.keywords,
            strong=self.cfg.news.strong_keywords,
            seen=self.state.seen_news,
            limit=self.cfg.news.max_items,
            exclude=self.cfg.news.exclude_keywords,
        )
        self.state.seen_news = seen
        if not hits:
            return []

        # 纯消息、没有行情异动时单独限流：否则一天能刷十几封
        if not has_alerts and self.state.news_sent_at:
            try:
                gap = self.now - datetime.fromisoformat(self.state.news_sent_at)
                if gap < timedelta(minutes=self.cfg.limits.news_cooldown_minutes):
                    log.info("消息限流：%d 条推迟到下次一起发", len(hits))
                    return []
            except ValueError:
                pass
        return hits

    # ---------------------------------------------------------------- 推送

    def dispatch(self, subject: str, body: str) -> bool:
        if self.dry:
            log.info("[dry-run] 本应发送：%s", subject)
            out("\n----- 预览 -----\n" + subject + "\n" + body + "\n----- END -----")
            return True
        sent = 0
        for notifier in self.notifiers:
            name = getattr(notifier, "name", "?")
            try:
                notifier.send(subject, body)
                sent += 1
                log.info("已推送（%s）：%s", name, subject)
            except NotifierError as exc:
                log.error("推送失败（%s）：%s", name, exc)
            except Exception as exc:  # noqa: BLE001
                # 一个渠道的实现有 bug（比如 pythonw 下 stdout 是 None）不该拖垮整轮：
                # 还有别的渠道可能能发出去，而且这一轮已经取到数了，白跑很浪费。
                log.error("推送渠道 %s 异常：%s: %s", name, type(exc).__name__, exc)
        if sent == 0:
            log.error("所有推送渠道都失败了")
        return sent > 0

    # ---------------------------------------------------------------- 主流程

    def run(self, mode: str = MODE_RUN) -> int:
        cfg = self.cfg
        if not cfg.enabled:
            log.info("配置 enabled: false，跳过")
            return EXIT_OK

        phase = self.phase
        if mode in (MODE_SUMMARY, MODE_PREMARKET, MODE_TEST):
            # 一天只跑一次的入口，留一行启动日志：
            # 这样「没跑到」和「跑了但崩了」在日志里能区分开
            log.info("启动：%s（%s）", mode, phase)

        if mode == MODE_RUN and phase not in (clock.PHASE_OPEN, clock.PHASE_LUNCH):
            return EXIT_OK

        self.state.reset_for(self.now.date())
        if self.state.mail_count >= cfg.limits.max_mails_per_day:
            log.info("已达当日上限 %d 封，跳过", cfg.limits.max_mails_per_day)
            return EXIT_OK

        try:
            reports, fresh_all = self.collect()
        except ProviderError as exc:
            log.error("本轮跳过：%s", exc)
            return EXIT_PROVIDER_FAIL

        if mode == MODE_RUN and not fresh_all:
            log.info("行情非当日，判定休市/未开盘，跳过")
            return EXIT_OK

        self.evaluate(reports)
        alerts = [a for r in reports for a in r.alerts]
        news = self.collect_news(mode, bool(alerts))

        should_send = bool(alerts) or bool(news) or mode in (MODE_SUMMARY, MODE_TEST)
        if mode == MODE_PREMARKET:
            should_send = bool(alerts or news)
        if mode == MODE_SUMMARY and not fresh_all and not news:
            log.info("非交易日且无新消息，跳过收盘总结")
            self.state.save(self.state_path)
            return EXIT_OK

        if not should_send:
            log.info("无异常｜%s", "；".join(str(r.quote) for r in reports))
            self.state.save(self.state_path)
            return EXIT_OK

        subject, body = render.compose(
            reports,
            news=news,
            mode=mode,
            phase=phase,
            now=self.now,
            fresh=fresh_all,
        )
        ok = self.dispatch(subject, body)

        if ok and not self.dry and mode != MODE_TEST:
            # 测试消息不占当日额度，也不写冷却时间：
            # 否则刚配好通道验证一下，就把当天 10 封配额用掉一封
            self.state.mail_count += 1
            stamp = self.now.isoformat(timespec="seconds")
            for alert in alerts:
                self.state.alert_sent_at[alert.key] = stamp
                if alert.flag_key:
                    self.state.level_flags[alert.flag_key] = True
            if news:
                self.state.news_sent_at = stamp

        self.state.save(self.state_path)
        log.info("结果：%s｜alerts=%d news=%d", "成功" if ok else "失败", len(alerts), len(news))
        return EXIT_OK if ok else EXIT_PROVIDER_FAIL

    # ---------------------------------------------------------------- 体检

    def check(self) -> int:
        """`mw check`：拉一次数、跑一遍规则、打印，**不推送也不写状态**。

        用来在上生产前确认「源能通、规则命中符合预期、配置没写错」。
        """
        try:
            reports, fresh_all = self.collect()
        except ProviderError as exc:
            out(f"✗ 取数失败：{exc}")
            return EXIT_PROVIDER_FAIL

        # 用副本判定，避免 check 污染真实状态
        saved_flags = dict(self.state.level_flags)
        saved_seeded = self.state.level_seeded
        try:
            self.evaluate(reports)
        finally:
            self.state.level_flags = saved_flags
            self.state.level_seeded = saved_seeded

        out(f"时段：{self.phase}｜行情：{'当日' if fresh_all else '非当日（休市或未开盘）'}")
        out(f"行情源：{', '.join(self.quote_chain.names)}")
        out(f"规则：{', '.join(getattr(r, 'name', '?') for r in self.rules)}")
        if self.notifier_error:
            # 体检阶段不硬失败，但必须显眼地告诉用户「真跑起来会发不出去」
            out(f"推送：✗ 配置有问题 —— {self.notifier_error}")
        else:
            out(f"推送：{', '.join(getattr(n, 'name', '?') for n in self.notifiers)}")
        if self.cfg.missing_env:
            out(
                "环境变量：✗ 缺少 "
                + "、".join(f"${{{n}}}" for n in self.cfg.missing_env)
                + "（体检照常进行，但定时任务会发不出消息）"
            )
        out("")
        for report in reports:
            out(render.render_preview(report))
            out("")
        return EXIT_OK
