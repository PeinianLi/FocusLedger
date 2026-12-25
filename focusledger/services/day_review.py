"""Local, read-only day narratives. Facts, user statements and inferences stay distinct."""
from __future__ import annotations

import re
import time
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from focusledger.services import analyst, classify, conversations, weekly

MODES = {"day": "本机日回顾", "effort": "本机工作回顾", "core": "本机工作分类", "rules": "本机分类说明"}
MODELS = {k: "FocusLedger · " + v for k, v in MODES.items()}
# Do not swallow edits, specific lookups, non-day ranges or requested tables.
OTHER = re.compile(
    r"邮件|邮箱|日历|截图|查找|搜索|记住|记忆|忘记|以后|删除|改成|改为|设为|归入|标[记注]|更改|修改|"
    r"批准|撤销|建议|计划|对比|比较(?!多|少|长|短|忙|的)|上[个一]?周|这周|本周|星期|礼拜|周[一二三四五六日天]|最近|上月|"
    r"前天|明天|过去|这几天|\d+[号年月日点时]|\d+[-/:：]\d+|多少|多久|几点|时长|占比|最长|排名|统计|"
    r"按小时|明细|详细列|列出每|昨天.*今天|今天.*昨天"
)
CORE = re.compile("核心工作|核心生产|productive_?core", re.I)
CRITERIA = re.compile(r"什么样|哪[种类]|标准|依据|规则|定义|条件|怎么算|如何[划判确分]|为什么|什么(是|才算)")
REVIEW = re.compile(r"(?:干|做|忙)(?:了)?(?:些|了些)?(?:啥|什么|哪些)|在忙什么|什么状态|状态如何|"
                    r"过得怎[么样]|状态怎[么样]|回顾|总结|描述一下.*(?:一天|节奏)|这一天过得")
EFFORT = re.compile(r"工作效率|效率如何|效率怎么|工作状态|工作表现|干了?一整天活|干了?[挺很]多活|工作投入|效率高不高")
FOLLOW = re.compile(r"^(?:那|再|你|好的|好|嗯)*(?:现在呢|更新后呢|改完呢|重新说[说下]|再说一遍|重新看看|再看看|"
                    r"重新看一下|更新一下|这个对吗|你觉得呢|说人话|简单说说|用自然语言说|不要表格)[吧吗呢]*$")
WAIT = re.compile(r"(?:我|自己|因为|就是|在|主要|一边|等)[^。！？?]{0,12}等(?:待)?(?:这个|那个)?"
                  r"(?:chatgpt|claude|ai|模型|助手)(?:给我|它|的|在|帮我)?(?:回|工作|跑|生成|处理|执行)", re.I)


@dataclass(frozen=True)
class Plan:
    day: date
    kind: str


def resolve(question: str, previous: dict | None, today: date) -> Plan | None:
    q = re.sub(r"[\s，,。！？?!]+", "", question)
    if len(q) > 220 or OTHER.search(q) or conversations.response_style(question) == "table":
        return None
    if re.search(r"帮我把|请把|需要把|应该把|算[在成]|[把将].{1,32}(归|改|调|算|设)|修正", q):
        return None
    if CORE.search(q) and CRITERIA.search(q) and not re.search("改|帮我把|请把", q):
        return Plan(today, "rules")
    if CORE.search(q) and re.search("哪些应用|什么应用|哪些软件|哪些程序|有哪些|哪几个|哪些被", q):
        return Plan(today - timedelta(days=int("昨天" in q)), "core")
    if "今天" in q and re.search("工作|干|忙", q) and WAIT.search(q):
        return Plan(today, "effort")
    if re.search(r"在.{1,20}(?:里|上|中)(?:都|面|主要)?(?:干|做|忙)|网站|浏览器|游戏|视频|项目|文件|窗口|"
                 r"(?:上午|下午|晚上|早上|中午|凌晨).{0,6}(?:干|做|忙)", q):
        return None
    if ("今天" in q or "昨天" in q or "这一天" in q) and (EFFORT.search(q) or REVIEW.search(q)):
        return Plan(today - timedelta(days=int("昨天" in q)), "effort" if EFFORT.search(q) else "day")
    if not previous:
        return None
    # A short follow-up can use the last local report, never an unrelated chat.
    kind = next((k for k, v in MODELS.items() if v == previous["model"]), None)
    last = previous["question"]
    if kind is None and (("今天" in last and CORE.search(last)) or
                         re.search(r"已经被?(划为|归为|归类|分类)|分类.*生效", last)):
        kind = "core"
    if kind is None or not (FOLLOW.fullmatch(q) or
                            (conversations.response_style(question) == "prose" and len(q) < 45
                             and re.search(r"描述|说明|说说|讲讲|重说|表格|工具结果", q))):
        return None
    stamp = datetime.fromisoformat(previous["created_at"]).astimezone().date()
    if stamp != today:
        return None
    when = stamp - timedelta(days=int("昨天" in last or previous["answer"].startswith("昨天")))
    return Plan(when, kind)


def _name(app):
    name = re.sub(r"[\r\n|*#\x60<>\[\]]", " ", re.sub(r"(?i)\.exe$", "", app))[:60]
    return {"chrome": "Chrome", "claude": "Claude", "chatgpt": "ChatGPT", "code": "VS Code"}.get(
        name.casefold(), name)


def _joined(names):
    return "、".join(names[:-1]) + " 和 " + names[-1] if len(names) > 1 else "".join(names)


def _rules():
    return ("“核心工作”指直接推进任务的活动，例如编辑代码、撰写文档。系统先看你手动改过的分类，再看是否关联了"
            "交付任务、已有的分类规则，以及网站、进程和窗口标题。标记为睡眠或离开的时段优先按空闲处理。\n\n"
            "例如，代码编辑器默认算核心工作。ChatGPT 和 Claude 桌面版默认归为通用知识，你可以单独把它们"
            "改成核心工作。这个标签描述的是应用用途，无法衡量任务完成得好不好。")


def _core(facts, prefix):
    durations, manual = Counter(), set()
    for s in facts.activity:
        app = s.get("process_name")
        if not app or app == analyst.UNKNOWN_APP or s.get("category") != classify.PRODUCTIVE_CORE:
            continue
        if not s.get("duration_seconds"):
            continue
        durations[app] += s["duration_seconds"]
        if s.get("matched_by") == classify.MATCH_MANUAL:
            manual.add(app)
    if not durations:
        return prefix + "还没有归入核心工作的应用片段。只看分类，无法判断你是否完成了工作。"
    items = [f"{_name(app)}（{weekly.duration(sec)}）" for app, sec in durations.most_common(8)]
    text = prefix + "归到核心工作的前台时段合计 " + weekly.duration(sum(durations.values())) + "，"
    text += ("其中排在前面的有" if len(durations) > 8 else "涉及 ") + "、".join(items) + "。"
    if manual:
        text += _joined([_name(a) for a in durations if a in manual][:5]) + " 命中了你手动设置的规则。"
    return text


def _self_report(conn, cid, question, today):
    """Recall just explicit, same-day cues. No email, assistant guesses or prior instructions."""
    rows = conn.execute(
        "SELECT question FROM conversation_turns WHERE conversation_id=? AND date(created_at,'localtime')=? "
        "ORDER BY created_at DESC, rowid DESC LIMIT 48", (cid, today.isoformat()))
    waiting = coding = None
    for text in [question, *(r[0] for r in rows)]:
        compact = re.sub(r"[\s,，。]+", "", text.lower())
        if re.search(r"昨天|上周|以前|前天|假如|假设|如果|(?<!不)是不是|可能是|比如说你|示例|举个例子", compact):
            continue
        if re.search(r"说错了|记错了|撤回刚才", compact):
            break
        if re.search(r"(?:写代码|编程|vibecoding|等(?:ai|模型)回复)(?:了)?(?:吗|多久|多长|了没|没有|嘛)", compact):
            continue
        if waiting is None:
            if re.search(r"(?:没|没有|不是|并非|并不)(?:在|为了)?等", compact):
                waiting = False
            elif WAIT.search(compact):
                waiting = True
        if coding is None and re.search(r"我.{0,32}(?:写代码|编程|vibecoding)", compact):
            phrase = re.search(r"我.{0,32}?(?:写代码|编程|vibecoding)", compact)[0]
            if not re.search("想|打算|准备|计划|要不要|吗|你帮|有没有|是否|好像", phrase):
                coding = not re.search(r"没|没有|不是|并非|并不", phrase)
    return bool(waiting), bool(coding)


def _block_text(block):
    apps = [a for a in block["app_minutes"] if a["minutes"] > 0]
    if not apps:
        return ""
    span = block["start"] + " 到 " + block["end"]
    if len(apps) == 1:
        return f"{span} 这段活跃时间里，前台主要是 {_name(apps[0]['app'])}。"
    parts = [f"{_name(a['app'])} 约 {weekly.duration(a['minutes'] * 60)}" for a in apps[:3]]
    return f"{span} 你在多个应用之间切换。按前台时间算，" + "，".join(parts) + "。"


def render(facts, summary, plan, today, report):
    prefix = "今天" if plan.day == today else "昨天"
    if plan.kind == "core":
        return _core(facts, prefix)
    waiting, coding = report
    known = Counter({app: values[0] for app, values in facts.totals_by("process_name").items()
                     if app != analyst.UNKNOWN_APP and values[0] > 0})
    if not known:
        return prefix + "没有足够的前台应用记录，无法判断你在做什么。"
    blocks = [b for b in summary["focus_blocks"] if b["app_minutes"]]
    sleep = [s for s in summary.get("marked_absent", []) if s["label"] == "sleep"]
    core = facts.totals_by("category").get(classify.PRODUCTIVE_CORE, [0])[0]
    apps = _joined([_name(a) for a, _ in known.most_common(3)])
    paragraphs = []
    if plan.kind == "effort":
        if core:
            paragraphs.append(f"{prefix}有 {weekly.duration(core)}的前台活动被归为核心工作。"
                              "这个数字反映的是工具使用时间，无法直接衡量工作效率。")
        else:
            paragraphs.append(f"{prefix}没有活动被归为核心工作。仅凭这一点无法判断你有没有完成任务。")
    elif coding:
        paragraphs.append(f"你说{prefix}在写代码。桌面上，{apps} 是你用得最多的几个应用。")
    else:
        paragraphs.append(f"{prefix}前台时间最长的应用是 {apps}。")
    timeline = []
    if plan.kind == "day":
        if sleep:
            times = "、".join(s["start"] + " 到 " + s["end"] for s in sleep[:3])
            timeline.append((sleep[0]["start"], "你把 " + times + " 标成了睡眠。"))
        if len(blocks) > 1:
            second = blocks[1]
            names = [_name(a["app"]) for a in second["app_minutes"][:2] if a["minutes"] >= 1]
            if names:
                timeline.append((second["start"], f"{second['start']} 到 {second['end']}，"
                                 f"前台主要是 {_joined(names)}。"))
    if blocks:
        timeline.append((blocks[0]["start"], _block_text(blocks[0])))
    if timeline:
        paragraphs.append("".join(s for _, s in sorted(timeline)))
    elif not facts.attention_tracked:
        paragraphs.append("这天缺少键鼠活动记录，无法估计活跃时间。")
    if waiting:
        paragraphs.append("你提到过会等 AI 回复。只看前台窗口，分不清哪些时间是在等任务跑完，"
                          "哪些是单独休息，也不能把整段浏览器时间都算成娱乐。")
    if plan.kind == "effort":
        paragraphs.append("要判断效率，更有用的是核对原本想做的事和实际完成的事。"
                          "你最想推进的那件事，最后做到哪一步了？")
    return "\n\n".join(filter(None, paragraphs))


def answer(conn, config, question, cid, plan, *, today, on_tool_call=None):
    started = time.perf_counter()
    model = MODELS[plan.kind]
    args = {"date": plan.day.isoformat()}
    calls = []
    if plan.kind == "rules":
        text = _rules()
    else:
        ledger = analyst.Ledger(conn, config)
        day = args["date"]
        if day not in ledger.tracked_dates():
            text = day + " 没有桌面活动记录，无法判断当天的工作或休息情况。"
        else:
            summary = analyst.tool_day_summary(ledger, args)
            call = analyst.ToolCall("day_summary", args, time.perf_counter() - started, summary)
            calls.append(call)
            if on_tool_call:
                on_tool_call(call)
            report = (_self_report(conn, cid, question, today)
                      if day == today.isoformat() and plan.kind != "core" else (False, False))
            text = render(ledger.day(day), summary, plan, today, report)
    turn = conversations.append_turn(conn, cid, question, text, model)
    return analyst.AnalysisResult(question, model, text, "answered", 0, time.perf_counter() - started,
                                  tool_mode="local", tool_calls=calls, turn_id=turn)
