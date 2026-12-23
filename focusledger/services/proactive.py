"""At most one suggestion per sensor, derived from permitted local summaries only."""
from datetime import datetime, timedelta

from focusledger.services import settings


def activity_tip(db, stats, now):
    today = now.date()
    if now.hour >= 2:
        minutes = int(sum(h["focus"] for h in stats["hours"][now.hour-2:now.hour]) / 60)
        if minutes >= 90:
            return dict(title="要休息一下吗？", detail=f"刚过去的两个整点小时内，估算专注了 {minutes} 分钟。",
                        label="看时间线", route="activity")
    monday = today - timedelta(days=today.weekday()+7)
    dates = [(monday + timedelta(days=i)).isoformat() for i in range(7)]
    seen = {r[0] for r in db.execute(
        "SELECT local_date FROM activity_segments WHERE local_date BETWEEN ? AND ? "
        "UNION SELECT local_date FROM raw_activity_events WHERE local_date BETWEEN ? AND ?",
        (dates[0], dates[-1], dates[0], dates[-1]))}
    if not seen:
        return None
    missing = [d[5:] for d in dates if d not in seen]
    if not missing and today.weekday() > 1:
        return None
    detail = f"{dates[0]} 至 {dates[-1]} 有 {len(seen)}/7 天留下活动记录。"
    if missing:
        detail += "、".join(missing) + " 缺记录，统计时会跳过。"
    return dict(title="上周回顾有缺口" if missing else "上周的记录可以回顾了", detail=detail,
                label="回顾上周", question="上周我都干了些啥？")


def mail_tip(stats, state, grants, now):
    if not stats.get("linked_count"):
        return None
    done = stats.get("synced_today")
    total = stats["linked_count"]
    if done is not None and done < total:
        return dict(title="邮箱统计可能不完整",
                    detail=f"今天已完整读取 {done}/{total} 个 Outlook 账号的本地缓存，请检查其余账号。",
                    label="查看同步状态", route="mail")
    last = stats.get("last_read")
    if state == "partial" or not last or now - datetime.fromisoformat(last).astimezone() >= timedelta(days=1):
        return dict(title="邮箱统计可能不完整",
                    detail="最近的读取未覆盖所有邮箱。" if state == "partial" else "最近 24 小时没有成功同步记录。",
                    label="查看同步状态", route="mail")
    inbox = stats["totals"]["inbox"]
    if not inbox:
        return None
    tip = dict(title="今天有新邮件", detail=f"已同步的记录有 {inbox} 封收件。是否已读、是否需要回复尚未判断。")
    if grants.get("outlook") and grants.get("analyst"):
        return dict(tip, label="查看待办", question="总结今天的邮件，有哪些待办？")
    return dict(tip, label="查看统计", route="mail")


def suggestion(db, item, now):
    key = item["id"]
    grants = item["permissions"]
    if not (grants.get("suggestions") and grants.get("overview") and grants.get("history", True)):
        return None
    if settings.get_setting(db, "dashboard.dismissed." + key) == now.date().isoformat():
        return None
    stats = item.get("summary")
    if not stats:
        return None
    if key == "activity":
        return activity_tip(db, stats, now)
    if key == "mail":
        return mail_tip(stats, item["state"], grants, now)


# Desktop notices are independent of the dashboard being open. Never put a
# window title, mail content, question or screenshot in Windows notification history.
DESKTOP_SETTING = "tray.proactive.enabled"
TEST_MESSAGE = "这是一条测试通知。看到它说明 Windows 能显示 FocusLedger 的提醒。"
DESKTOP_TEXT = {
    "activity": "有一条桌面活动提醒，打开看板右上角的铃铛查看。",
    "mail": "有一条邮箱提醒，打开看板右上角的铃铛查看。",
}


def desktop_enabled(db):
    return settings.get_setting(db, DESKTOP_SETTING, "0") == "1"


def notify_desktop(db, registry, now, send):
    """Run on the singleton tray. Test notifications never use this budget."""
    if not 8 <= now.hour < 22 or not desktop_enabled(db):
        return False
    last = settings.get_setting(db, "tray.proactive.last")
    if last and now - datetime.fromisoformat(last) < timedelta(hours=2):
        return False
    day = now.date().isoformat()
    for key, message in DESKTOP_TEXT.items():
        sent = "tray.proactive.sent." + key
        if settings.get_setting(db, sent) == day:
            continue
        sensor = registry.get(key)
        grants = registry.grants(db, sensor)
        if not (grants.get("overview") and grants.get("suggestions") and grants.get("history", True)):
            continue
        if settings.get_setting(db, "dashboard.dismissed." + key) == day:
            continue
        item = dict(id=key, permissions=grants, **sensor.status(db))
        if key == "activity" and item["state"] != "running":
            continue
        item["summary"] = sensor.summary(db)
        # Recheck permissions and dismissal after computing the local summary.
        item["permissions"] = registry.grants(db, sensor)
        if suggestion(db, item, now) and desktop_enabled(db) and send(message):
            settings.set_setting(db, sent, day)
            settings.set_setting(db, "tray.proactive.last", now.isoformat())
            return True
    return False
