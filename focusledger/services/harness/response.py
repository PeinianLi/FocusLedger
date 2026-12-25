"""Validate the answer and render only changes that are actually pending."""

from __future__ import annotations

import re

from focusledger.services import context
from focusledger.services.harness.grounding import ungrounded_numbers
from focusledger.services.harness.types import AnalysisResult


def _answer_issue(answer, prose):
    """Reject mislabeled metrics even when the scalar passed the number check."""
    if prose and re.search(r"(?m)^\s*\|.+\||^.*\|[ :|-]{3,}\||^\s*(?:#{1,6}|[-•*])\s|"
                           r"\b(?:day_summary|top_apps|focus_blocks|attention_state_hours)\b", answer):
        return ("ignored prose request", "Use two short conversational paragraphs. No tables, headings, "
                "bullets, tool names or field labels. Unknown category means unclassified only. "
                "Give the answer now, without more tool calls.")
    text = re.sub(r"[*_\x60 \t]", "", answer)
    if re.search(r"(?:(?:未知|unknown)[^\n。]{0,16}(?:类别|分类)|未分类)[^\n。]{0,40}"
                 r"(?:锁屏|睡眠|屏幕锁|系统活动|系统界面|无法识别的程序)", text, re.I):
        return ("confused unknown category and unavailable foreground",
                "An unknown category means unclassified activity. It cannot establish lock, system UI, "
                "sleep or absence. Answer again without that inference.")
    if re.search(r"(?:说明|表明|可见|证明|意味着)(?:这段时间|期间)?(?:您|你)?(?:一直|全程|始终|持续)"
                 r"(?:都)?在?(?:操作|使用|工作|专注)|"
                 r"(?:坐在电脑前|屏幕前总?时[长间]|真正专注|实际专注|真正投入|系统锁屏时间|工作效率|实际效率)"
                 r"(?:约|是|有|为|只有|大约|了|共|[:：])*[\d.]+(?:个?小时|分钟|%|％)|"
                 r"(?:productivity|workefficiency|screentime)(?:is|was|of|:)?[\d.]+(?:hours?|%)", text, re.I):
        return ("unsupported interpretation", "Describe recorded coverage and input-weighted time only. "
                "Neither proves physical presence, lock duration, actual focus or work efficiency. "
                "Do not assign a whole activity block to its main app. Answer without another call.")
    return None


def _safe_reply(calls, chinese):
    """Last resort after repeated unsupported interpretations, using current results only."""
    day = next((c.result for c in reversed(calls)
                if c.name == "day_summary" and "recorded_hours" in c.result), None)
    if not day:
        return ("已有记录不足以可靠地回答这个问题。" if chinese else
                "I couldn't verify this answer against the available records.")
    hours = day["recorded_hours"]
    if chinese:
        names = [re.sub(r"(?i)\.exe$", "", a["app"]) for a in day.get("top_apps", [])[:4]]
        apps = ("前台应用主要有 " + "、".join(names) + "。") if names else ""
        return (f"{day['date']} 的桌面记录覆盖了 {hours} 小时，可能包括离开电脑的时间。{apps}"
                "键鼠活动记录无法证明你全程都在工作，也不能用来给工作效率打分。")
    return (f"Desktop records cover {hours} hours on {day['date']}, including possible time away. "
            "Input activity alone cannot measure work efficiency.")



def finalize(result: AnalysisResult, request: context.RequestContext, *, prose: bool, public: bool) -> None:
    question = result.question
    if not public and result.answer:
        chinese = bool(re.search(r"[\u3400-\u9fff]", question))
        refused = re.search(r"无法|不能|无权|不支持|没有权限|做不到|\b(?:cannot|can't|unable|not allowed)\b",
                            result.answer, re.I)
        failed_rules = [call for call in result.tool_calls
                        if call.name == "correct_category" and "error" in call.result]
        if failed_rules and not result.proposals and not refused:
            result.answer = ("没有生成分类提案。请确认完整应用名和分类，进程名要能匹配最近 7 个有记录日里的应用。"
                             if chinese else "No rule was proposed. Check the exact app name and category "
                             "against the last seven tracked days.")
        elif result.proposals and chinese and not refused:
            # State what the backend actually queued, not a projected change in screen time.
            details = []
            for item in result.proposals:
                preview = item.preview
                if item.action == "correct_category":
                    details.append(f"将 {preview['pattern']} 归为 {preview['new_category']}")
                elif item.action == "mark_absent":
                    label = {"sleep": "睡眠", "away": "离开", "offline": "离线", "meal": "用餐", "break": "休息"}
                    what = item.arguments["label"]
                    target = (f"{preview['from']} 到 {preview['to']}" if preview['stretches'] == 1
                              else f"匹配到的 {preview['stretches']} 段时间")
                    details.append(f"将 {preview['date']} 的{target}标为{label[what]}")
            result.answer = "待你确认后生效。" + "，".join(details) + "。"
            if any(item.action == "mark_absent" for item in result.proposals):
                result.answer += "离开时段仍保留在记录中，活跃度按零计算。"
        elif not result.proposals and _answer_issue(result.answer, prose):
            result.answer = _safe_reply(result.tool_calls, chinese)

    result.ungrounded_numbers = ungrounded_numbers(
        result.answer, request.grounding_sources(question, result.tool_calls)
    )
