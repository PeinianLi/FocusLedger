"""Local calendar-week answers for the dashboard, independent of the selected LLM."""
from __future__ import annotations

import re
import time
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, timedelta

from focusledger.services import analyst, conversations
from focusledger.services.browser import BROWSER_PROCESSES, fingerprinted_sites

MODEL = "FocusLedger · 本机周报"
LABELS = {"gaming": "游戏", "entertainment": "其他娱乐", "learning_general": "学习",
          "productive_core": "核心工作", "neutral_educational": "通用知识", "communication": "沟通",
          "social": "社交", "admin": "事务", "unknown": "未分类", "idle": "空闲",
          "attention_gap": "注意力空档"}
SITES = fingerprinted_sites()
LAST = re.compile(r"上(?:一|个|一个)?(?:周|星期|礼拜)")
COMPLETE = re.compile(r"(?:最近|最后|上一个).{0,7}(?:完整|每天都有|七天都有|7天都有).{0,8}(?:周|星期)")
FOLLOW = re.compile(r"^(?:那|再|你|帮我|请|按天|具体|每天|分别|详细|仔细|列一|展开|都|平均|哪天|还有|我|这几天|其中|周[一二三四五六日天])")
SKIP = re.compile(r"删除|修改|纠正|更改|改成|标记|记住|以后|目标|提醒|发送|邮件|邮箱|比较|对比|相比|差[异多少]|"
                  r"今天|昨天|前天|本周|这周|下周|上上周|上个月|\d+[年月日号]|[0-9]-[0-9]|为什么|建议|计划|推荐|如何")


@dataclass(frozen=True)
class Plan:
    monday: date | None  # None asks for the latest ended week with all seven dates.
    focus: str


def previous_monday(today: date) -> date:
    return today - timedelta(days=today.weekday() + 7)


def week(start: date) -> list[str]:
    return [(start + timedelta(days=i)).isoformat() for i in range(7)]


def latest_covered(dates, today: date) -> date | None:
    seen = set(dates)
    limit = previous_monday(today).isoformat()
    for value in sorted(seen, reverse=True):
        if value > limit:
            continue
        day = date.fromisoformat(value)
        if day.weekday() == 0 and seen.issuperset(week(day)):
            return day
    return None


def resolve(question: str, previous: dict | None, today: date) -> Plan | None:
    """Only take unambiguous read requests. Other questions stay with the analyst."""
    q = re.sub(r"\s+", "", question)
    if len(q) > 85 or SKIP.search(q) or re.search(
            r"上周[一二三四五六日天末]|上星期[一二三四五六日天]|[上下]班|上[午晚]|晚上|凌晨|小时以上|每周|下载|安装|搜索|内容|新闻|视频|讲了|学习|工作|回复|设置|帮我把|写个|撰写|帮我写", q):
        return None
    game = bool(re.search(r"游戏|打了多久|玩了|玩过|玩的是|玩什么|玩多久", q))
    fun = bool(re.search(r"娱乐|休闲|消遣", q))
    focus = "both" if game and fun else "gaming" if game else "entertainment" if fun else ""
    if COMPLETE.search(q):
        return Plan(None, focus or "coverage")
    overview = re.search(r"(?:做|干|忙)(?:了|的)?(?:些|了些)?(?:啥|什么|哪些)|时间[都花用]|活动概览|周报|回顾|总结.*(?:周|活动)", q)
    if LAST.search(q):
        if not (focus or overview or re.fullmatch(r"上周[呢？?]*", q)):
            return None
        return Plan(previous_monday(today), focus or "overview")
    if not previous or previous.get("model") != MODEL:
        return None
    # Only a locally generated report can anchor a follow-up. Never reuse its numbers.
    anchor = re.match(r"^(\d{4}-\d\d-\d\d) 至 \d{4}-\d\d-\d\d · (\S+)", previous["answer"])
    if not anchor or re.search(r"最近|过去|星期[一二三四五六日天]|周[一二三四五六日天末]|刚才的邮件", q):
        return None
    if not focus and not overview and not (FOLLOW.search(q) and len(q) <= 18 and re.search(
            r"仔细识别|具体一点|详细点|按天|每天|哪天|分别|展开|平均|列一|多少时间|做了什么", q)):
        return None
    prior = {title: key for key, title in HEADINGS.items()}.get(anchor[2], "overview")
    return Plan(date.fromisoformat(anchor[1]), focus or ("overview" if overview or prior == "coverage" else prior))


HEADINGS = {"overview": "活动回顾", "gaming": "游戏", "entertainment": "娱乐", "both": "休闲合计",
            "coverage": "最近七天都有记录的自然周"}


def source(segment: dict) -> str:
    app = str(segment.get("process_name") or "")
    if app.casefold() in BROWSER_PROCESSES:
        site = segment.get("site")
        return str(site) if site in SITES else "浏览器（站点未细分）"
    if not app or app == "(unknown)":
        return "应用未识别"
    name = re.sub(r"(?i)\.exe$", "", app)
    if name.lower() in ("steam", "steamwebhelper", "epicgameslauncher", "battle.net", "galaxyclient"):
        return name + "（平台组件）"
    if name.lower() in ("game", "launcher"):
        return app + "（名称不明确）"
    return re.sub(r"[\r\n|*#\x60]", " ", name)[:70]


def collect(ledger, start: date) -> dict:
    """Classify before grouping. A segment belongs to one category and one source."""
    dates = week(start)
    tracked = set(ledger.dates_between(dates[0], dates[-1]))
    totals, sources, daily = Counter(), defaultdict(Counter), {}
    platform = 0.0
    daily_sources = {}
    for day in dates:
        if day not in tracked:
            continue
        facts = ledger.day(day)
        if facts.recorded_seconds <= 0:
            continue
        counts = Counter()
        by_source = defaultdict(Counter)
        for segment in facts.activity:
            category = str(segment.get("category") or "unknown")
            seconds = float(segment.get("duration_seconds") or 0)
            if seconds <= 0:
                continue
            counts[category] += seconds
            name = source(segment)
            sources[category][name] += seconds
            by_source[category][name] += seconds
            if category == "gaming" and name.endswith("（平台组件）"):
                platform += seconds
        daily[day] = dict(counts)
        daily_sources[day] = {k: v.most_common(2) for k, v in by_source.items()}
        totals.update(counts)
    return dict(dates=dates, missing=[d for d in dates if d not in daily], days=len(daily),
                seconds=dict(totals), daily_seconds=daily, platform_seconds=platform,
                daily_sources=daily_sources, top_sources={k: v.most_common(8) for k, v in sources.items()})


def duration(seconds):
    if 0 < seconds < 60:
        return "不足 1 分钟"
    h, m = divmod(int(seconds / 60 + 0.5), 60)
    return (f"{h} 小时 " if h else "") + f"{m} 分钟"


def render(data, focus, *, detail=False):
    dates, n = data["dates"], data["days"]
    lines = [f"{dates[0]} 至 {dates[-1]} · {HEADINGS[focus]}"]
    if not n:
        return lines[0] + "\n\n这周没有可用记录，无法估算时长。"
    if data["missing"]:
        lines.append(f"仅 {n}/7 天有记录。{'、'.join(data['missing'])} 缺记录，日均只除以 {n} 个有记录日。")
    else:
        lines.append("周一至周日每天都有记录，无法保证每天全程覆盖。")
    if focus == "coverage":
        return "\n\n".join(lines)
    totals = data["seconds"]
    categories = ["entertainment", "gaming"]
    if focus == "gaming":
        categories = ["gaming"]
    elif focus == "overview":
        categories = [k for k, s in Counter(totals).most_common()
                      if k not in {"idle", "attention_gap", "unknown"} and s > 0][:6]
    if focus in ("both", "entertainment"):
        total = sum(totals.get(k, 0) for k in categories)
        lines.append(f"**娱乐含游戏共 {duration(total)}**，有记录日平均 {duration(total/n)}。")
    for k in categories:
        value = totals.get(k, 0)
        details = "、".join(f"{name} {duration(s)}" for name, s in data["top_sources"].get(k, [])[:5])
        lines.append(f"- **{LABELS.get(k, k)} {duration(value)}**，日均 {duration(value/n)}。"
                     + (f"主要有 {details}。" if details else ""))
    if "gaming" in categories and data["platform_seconds"]:
        platform = data["platform_seconds"]
        lines.append(f"游戏分类含 {duration(platform)} 平台组件。扣除后，游戏相关前台时间为 "
                     f"**{duration(totals['gaming'] - platform)}**，仍可能包含挂机。")
    if focus == "overview" and totals.get("unknown"):
        lines.append(f"另有 {duration(totals['unknown'])} 前台时间未分类。")
    if focus == "overview" and not categories:
        lines.append("这周没有可归类的活动。")
    if focus != "overview":
        peak = max(data["daily_seconds"], key=lambda day: sum(data["daily_seconds"][day].get(k, 0) for k in categories))
        peak_seconds = sum(data["daily_seconds"][peak].get(k, 0) for k in categories)
        if peak_seconds:
            label = "游戏" if focus == "gaming" else "休闲（含游戏）"
            lines.append(f"有记录的日子里，{peak} 的{label}最多，共 {duration(peak_seconds)}。")
        lines += ["| 日期 | 游戏 | 其他娱乐 |" if focus != "gaming" else "| 日期 | 游戏 |",
                  "|---|---|---|" if focus != "gaming" else "|---|---|"]
        for day, label in zip(dates, "一二三四五六日"):
            counts = data["daily_seconds"].get(day)
            values = [duration(counts.get(k, 0)) if counts is not None else "缺记录"
                      for k in (["gaming"] if focus == "gaming" else ["gaming", "entertainment"])]
            lines.append(f"| {day} 周{label} | " + " | ".join(values) + " |")
    if detail:
        lines.append("### 每天的主要来源")
        for day, sources in data["daily_sources"].items():
            parts = []
            for k in categories:
                if k in sources:
                    parts.append(LABELS[k] + " · " + "、".join(f"{name} {duration(t)}" for name, t in sources[k]))
            if parts:
                lines.append(f"- {day} " + " / ".join(parts))
        lines.append("每类每天最多列两项。无法确定站点的浏览器记录没有推断成具体内容。")
    lines.append("统计为前台时长，无法确认实际游玩或观看时间。浏览器按分类片段归属，时长按秒汇总后取整。")
    return "\n".join(lines)


def answer(conn, config, question, conversation_id, plan, *, today=None, on_tool_call=None):
    started = time.perf_counter()
    ledger = analyst.Ledger(conn, config)
    start = plan.monday or latest_covered(ledger.tracked_dates(), today or date.today())
    if start is None:
        payload = {"dates": [], "days": 0}
        text = "截至上周日，还没有找到周一至周日每天都有记录的自然周。"
    else:
        payload = collect(ledger, start)
        text = render(payload, plan.focus, detail=bool(re.search(r"具体|识别|详细|仔细|展开|都干了些啥|明细", question)))
    elapsed = time.perf_counter() - started
    call = analyst.ToolCall("calendar_week", {"focus": plan.focus}, elapsed, payload)
    if on_tool_call:
        on_tool_call(call)
    turn_id = conversations.append_turn(conn, conversation_id, question, text, MODEL)
    return analyst.AnalysisResult(question, MODEL, text, "answered", 0, elapsed,
                                  tool_mode="local", tool_calls=[call], turn_id=turn_id)
