"""邮件/消息正文渲染。

纯函数：给定行情和告警，吐 (subject, body)。不发网络请求，所以好测。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from .config import Target
from .models import Alert, NewsItem, Quote

MODE_RUN = "run"
MODE_SUMMARY = "summary"
MODE_PREMARKET = "premarket"
MODE_TEST = "test"


@dataclass
class TargetReport:
    """一个标的这一轮的完整快照，渲染和测试都用它。"""

    target: Target
    quote: Quote
    index_quote: Quote | None = None
    peers: list[Quote] = field(default_factory=list)
    alerts: list[Alert] = field(default_factory=list)


def _title_of(report: TargetReport) -> str:
    return report.quote.name or report.target.name or report.quote.code


def compose(
    reports: list[TargetReport],
    *,
    news: list[NewsItem],
    mode: str,
    phase: str,
    now: datetime,
    fresh: bool,
    banner: str = "market-watch",
) -> tuple[str, str]:
    first = reports[0] if reports else None
    alerts = [a for r in reports for a in r.alerts]
    urgent = any(a.urgent for a in alerts)

    # 非当日数据必须显式标出来，否则「涨 +17.98%」会被误读成今天涨的
    data_tag = ""
    if first and not fresh:
        stamp = first.quote.ts.strftime("%m-%d") if first.quote.ts else "上一交易日"
        data_tag = f"〔{stamp} 数据，非今日〕"

    subject = _subject(reports, alerts, news, mode, urgent, data_tag)
    body = _body(reports, alerts, news, mode, phase, now, fresh, banner)
    return subject, body


def _subject(
    reports: list[TargetReport],
    alerts: list[Alert],
    news: list[NewsItem],
    mode: str,
    urgent: bool,
    data_tag: str,
) -> str:
    head = "⚠ " if urgent else ""
    if len(reports) == 1:
        r = reports[0]
        snap = f"{_title_of(r)} {r.quote.price:.3f} {r.quote.pct:+.2f}%"
        if alerts:
            return f"{head}{_title_of(r)} {alerts[0].title}"
        if mode == MODE_SUMMARY:
            return f"收盘总结{data_tag} {snap}"
        if mode == MODE_PREMARKET:
            return f"盘前简报 {snap}"
        if mode == MODE_TEST:
            return "测试消息：通道正常"
        return f"消息提醒{data_tag} {snap}"

    names = "、".join(_title_of(r) for r in reports[:3])
    more = f" 等{len(reports)}只" if len(reports) > 3 else ""
    if alerts:
        return f"{head}{alerts[0].title}｜{names}{more}"
    kind = {MODE_SUMMARY: "收盘总结", MODE_PREMARKET: "盘前简报"}.get(mode, "消息提醒")
    return f"{kind}{data_tag}｜{names}{more}"


def _body(
    reports: list[TargetReport],
    alerts: list[Alert],
    news: list[NewsItem],
    mode: str,
    phase: str,
    now: datetime,
    fresh: bool,
    banner: str,
) -> str:
    lines = [
        f"生成时间：{now:%Y-%m-%d %H:%M}（{phase}）",
        "行情：" + ("当日实时" if fresh else "非当日（涨跌幅为上一交易日）"),
        "",
    ]

    for r in reports:
        lines += _target_block(r)
        lines.append("")

    if alerts:
        lines += ["== 触发的告警 =="]
        for a in alerts:
            lines.append(f"[{'紧急' if a.urgent else '提示'}] {a.title}")
            if a.detail:
                lines.append(f"       {a.detail}")
        lines.append("")

    if news:
        lines += ["== 相关消息 =="]
        lines += [f"· {n}" for n in news]
        lines.append("")

    lines += [
        "--",
        f"由 {banner} 按规则触发，不是投资建议。",
        "阈值见配置文件；不要用它替你做买卖决定。",
    ]
    return "\n".join(lines)


def _target_block(r: TargetReport) -> list[str]:
    q = r.quote
    t = r.target
    lines = [
        f"== {_title_of(r)}（{q.code}） ==",
        f"现价 {q.price:.3f}   涨跌 {q.pct:+.2f}%",
        f"日内 {q.low:.3f} ~ {q.high:.3f}｜成交额 {q.amount / 1e8:.2f} 亿",
    ]
    if t.shares and t.cost:
        cost_amount = t.cost * t.shares
        value = q.price * t.shares
        pnl = value - cost_amount
        lines.append(
            f"持仓 {t.shares} 份 × {t.cost:.3f} = 成本 {cost_amount:.0f} 元｜"
            f"市值 {value:.0f} 元｜浮动 {pnl:+.0f} 元（{pnl / cost_amount * 100:+.2f}%）"
        )
    if r.index_quote is not None:
        idx = r.index_quote
        lines.append(f"对标 {idx.name} {idx.price:.2f}  {idx.pct:+.2f}%")
        lines.append(f"偏离 {q.pct - idx.pct:+.2f} pct（正=溢价扩张，负=溢价收敛）")
    for p in r.peers:
        lines.append(f"同板块 {p.name} {p.price:.3f} {p.pct:+.2f}%")
    return lines


def render_preview(report: TargetReport) -> str:
    """`mw check` 用的单标的人读视图。"""
    q = report.quote
    lines = [
        f"{_title_of(report)}（{q.code}）",
        f"  现价 {q.price:.3f}  {q.pct:+.2f}%",
        f"  日内 {q.low:.3f} ~ {q.high:.3f}  成交额 {q.amount / 1e8:.2f} 亿",
        f"  行情时间 {q.ts:%Y-%m-%d %H:%M} " if q.ts else "  行情时间 未知",
    ]
    if report.index_quote is not None:
        idx = report.index_quote
        lines.append(f"  对标 {idx.name} {idx.price:.2f} {idx.pct:+.2f}%  偏离 {q.pct - idx.pct:+.2f}pct")
    for p in report.peers:
        lines.append(f"  同板块 {p.name} {p.price:.3f} {p.pct:+.2f}%")
    if report.alerts:
        lines.append("  命中规则：")
        for a in report.alerts:
            lines.append(f"    [{'紧急' if a.urgent else '提示'}] {a.key} → {a.title}")
    else:
        lines.append("  命中规则：无")
    return "\n".join(lines)
