"""Rebuild the standalone SVGs for both READMEs with Python's standard library."""

from pathlib import Path
from xml.sax.saxutils import escape

OUT = Path(__file__).resolve().parent / "images" / "guide"
WIDTH = 1120

# The first four colors are background, surface, text and secondary text.
PALETTE = {
    "light": ("#f5f8fc", "#ffffff", "#12253a", "#425971", "#cedae6",
              "#087764", "#435cce", "#7849b4", "#a15414"),
    "dark": ("#0e1622", "#172331", "#f2f7ff", "#b1c2d7", "#314156",
             "#57dfbe", "#8bacff", "#c6a1ff", "#ffbb72"),
}

ICONS = {
    "desktop": "M3 3h18v13H3z M12 16v5 M7 21h10",
    "mail": "M2 5h20v14H2z M2 6l10 8 10-8",
    "screen": "M3 9V3h6 M15 3h6v6 M21 15v6h-6 M9 21H3v-6 M8 12a4 4 0 1 0 8 0 4 4 0 1 0-8 0",
    "bank": "M2 8l10-6 10 6z M5 11v7 M12 11v7 M19 11v7 M2 21h20",
    "ask": "M3 3h18v14H9l-6 4z M7 8h10 M7 12h6",
    "model": "M12 2l3 7 7 3-7 3-3 7-3-7-7-3 7-3z",
    "tools": "M7 6l-5 6 5 6 M17 6l5 6-5 6 M14 3l-4 18",
    "verify": "M12 2l9 4v6q0 6-9 10-9-4-9-10V6z M8 12l3 3 5-6",
    "lock": "M5 10h14v11H5z M8 10V7a4 4 0 0 1 8 0v3 M12 14v3",
    "search": "M2 10a8 8 0 1 0 16 0 8 8 0 1 0-16 0 M16 16l6 6",
}


class Canvas:
    def __init__(self, lang, theme):
        self.lang = lang
        self.theme = theme
        self.bg, self.card, self.fg, self.sub, self.line, *self.colors = PALETTE[theme]
        self.mint, self.blue, self.purple, self.gold = self.colors
        self.parts = []

    def loc(self, en, zh):
        return zh if self.lang == "zh" else en

    def begin(self, height, title, fill=None):
        self.parts = [
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{WIDTH}" height="{height}" '
            f'viewBox="0 0 {WIDTH} {height}" role="img">',
            f"<title>{escape(title)}</title>",
            '<style>text{font-family:"Segoe UI","Microsoft YaHei","PingFang SC",'
            'system-ui,sans-serif} .mono{font-family:Consolas,monospace}</style>',
        ]
        self.box(0, 0, WIDTH, height, fill or self.bg, 24)

    def save(self, name):
        suffix = "" if name == "cover" else f"-{self.theme}"
        target = OUT / f"{name}-{self.lang}{suffix}.svg"
        target.write_text("\n".join([*self.parts, "</svg>", ""]), encoding="utf-8", newline="\n")

    def box(self, x, y, w, h, fill, r=12, stroke="none", alpha=1):
        self.parts.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{r}" '
                          f'fill="{fill}" stroke="{stroke}" opacity="{alpha}"/>')

    def path(self, d, stroke, width=2, fill="none", extra=""):
        self.parts.append(f'<path d="{d}" stroke="{stroke}" stroke-width="{width}" '
                          f'fill="{fill}" stroke-linecap="round" stroke-linejoin="round"{extra}/>')

    def label(self, x, y, s, size=20, color=None, weight=400, align="start", mono=False):
        font = ' class="mono"' if mono else ""
        self.parts.append(f'<text x="{x}" y="{y}" font-size="{size}" fill="{color or self.fg}" '
                          f'font-weight="{weight}" text-anchor="{align}"{font}>{escape(s)}</text>')

    def icon(self, x, y, name, color, plate=True):
        if plate:
            self.box(x - 23, y - 23, 46, 46, color, 14, alpha=0.12)
        self.path(ICONS[name], color, 2, extra=f' transform="translate({x - 12} {y - 12})"')

    def arrow(self, d, x, y, color, direction="right"):
        self.path(d, color)
        head = {"right": "m-7-6 7 6-7 6", "up": "m-6 7 6-7 6 7", "down": "m-6-7 6 7 6-7"}
        self.path(f"M{x} {y}{head[direction]}", color, 2.5)


def cover(c):
    c.begin(228, "FocusLedger", "#0c1421")
    c.parts.append(
        '<defs><linearGradient id="water" x2="100%" y2="45%">'
        '<stop stop-color="#122333"/><stop offset=".54" stop-color="#0c1825"/>'
        '<stop offset="1" stop-color="#103232"/></linearGradient>'
        '<linearGradient id="bars" x2="0" y2="100%"><stop stop-color="#61ecc5"/>'
        '<stop offset="1" stop-color="#239b93"/></linearGradient></defs>'
    )
    c.box(0, 0, WIDTH, 228, "url(#water)", 24)
    # The F mark is shared with the dashboard.
    c.box(47, 59, 66, 66, "#50d6b4", 20)
    c.path("M9 24V10h17l-3 4H13v10zM16 17h6l-3 4h-3z", "none", 0, "#0d2526",
           ' transform="translate(46 58) scale(2)"')
    c.label(131, 113, "FocusLedger", 62, "#f3f9ff", 700)
    c.label(49, 169, c.loc("Your day, on a local timeline.", "把一天的活动，留在本机时间线上。"),
            25, "#b6d3dc", 500)
    for x in range(594, 1075, 160):
        c.path(f"M{x} 41v138", "#37535d", 1, extra=' stroke-dasharray="3 6"')
        c.label(x, 203, f"{8 + (x-594)//40:02d}:00", 16, "#accccf", 400, "middle", True)
    for y in (56, 88, 120, 152):
        c.path(f"M579 {y}h507", "#27434c", 1)
    values = (9, 14, 7, 29, 46, 41, 51, 79, 59, 26, 16, 11, 25, 17, 19, 23,
              47, 64, 46, 72, 98, 87, 68, 47, 21, 16, 27, 44, 24, 15, 9)
    for i, h in enumerate(values):
        x = 588 + i * 16
        c.box(x, 152 - h, 12, h, "url(#bars)" if i < 21 else "#547793", 4)
    for start, end, color in ((0, 3, "#88adf8"), (3, 10, "#52ddbb"), (10, 14, "#c3a3f9"),
                              (14, 22, "#52ddbb"), (22, 26, "#88adf8"), (26, 31, "#c3a3f9")):
        c.box(588 + start * 16, 163, (end - start) * 16 - 5, 7, color, 3)
    c.path("M914 32v147", "#9ef9dd", 2)
    c.path("M908 29h12l-6 9z", "#9ef9dd", 1, "#9ef9dd")
    c.save("cover")


def sources(c):
    t = c.loc
    c.begin(500, t("How data reaches the workspace", "四类来源的数据去向"))
    for x, label in zip((36, 395, 769), (t("Source", "数据来自哪里"), t("Local record", "本机保存什么"),
                                         t("Where to use it", "从哪里查看"))):
        c.label(x, 44, label, 21, c.sub, 600)
    rows = [
        ("desktop", t("Desktop", "桌面活动"), t("Window + idle time", "前台窗口与空闲时长"),
         t("Activity ledger", "活动账本"), t("SQLite samples + segments", "SQLite 采样与归档时间段"),
         t("Dashboard & analyst", "看板与 AI 分析"), t("Timeline, apps, goals", "时间线、应用、目标用时")),
        ("mail", t("Mail", "电子邮件"), t("Outlook or file import", "手动同步或导入文件"),
         t("Mail metadata", "邮件元数据"), t("Separated by account alias", "按邮箱别名隔离"),
         t("Mail dashboard", "邮件看板"), t("Sent and received counts", "各账号收发统计")),
        ("screen", t("Screens", "屏幕截图"), t("Windows, opt-in", "Windows，需单独开启"),
         t("Changed frames", "发生变化的画面"), t("DPAPI protects image bytes", "DPAPI 保护图片内容"),
         t("Local viewer", "本机回看器"), t("Replay, notes, manual OCR", "回看、笔记、手动 OCR")),
        ("bank", t("Bank CSV", "银行流水 CSV"), t("Preview before import", "先预览，确认后导入"),
         t("Transactions", "交易记录"), t("DPAPI protects transaction data", "DPAPI 保护金额等内容"),
         t("Observations CLI", "命令行 observations"), t("Date-only entries stay separate", "仅有日期的流水单独列出")),
    ]
    for i, (icon, name, note, store, detail, view, use) in enumerate(rows):
        y, color = 109 + i * 104, c.colors[i]
        c.box(24, y - 44, 1072, 88, c.card, 15, c.line)
        c.icon(68, y, icon, color)
        for x, title, desc in ((109, name, note), (395, store, detail), (769, view, use)):
            c.label(x, y - 4, title, 22, c.fg, 600)
            c.label(x, y + 24, desc, 18, c.sub)
        for x in (329, 703):
            c.arrow(f"M{x} {y}h37", x + 37, y, color)
    c.save("sources")


def architecture(c):
    t = c.loc
    c.begin(486, t("Desktop activity on one device", "单机桌面活动架构"))
    c.box(23, 22, 1074, 149, c.card, 17, c.line)
    stages = [
        (51, t("Operating system", "操作系统"), t("Foreground app, title, idle time", "前台应用、窗口标题、空闲时长"), "platform/"),
        (402, t("Collector", "后台采集器"), t("One writer per ledger", "同一账本只运行一个采集器"), "agent/runner.py"),
        (753, t("SQLite ledger", "SQLite 活动账本"), t("Samples + archived segments", "近期采样与历史归档时间段"), "db/"),
    ]
    for x, title, subtitle, name in stages:
        c.label(x, 68, title, 25, c.fg, 600)
        c.label(x, 104, subtitle, 19, c.sub)
        c.label(x, 140, name, 18, c.mint, 500, mono=True)
    for x in (329, 680):
        c.arrow(f"M{x} 90h46", x + 46, 90, c.mint)
    c.arrow("M914 172v36", 914, 208, c.mint, "down")
    c.box(23, 218, 1074, 77, c.mint, 15, alpha=0.12)
    c.icon(57, 256, "tools", c.mint, False)
    c.label(90, 265, t("Python services", "Python 服务层"), 24, c.mint, 600)
    c.label(323, 264, t("Calculate durations, estimate attention and match goals", "计算应用时长、估算有效专注时间、匹配目标"),
            21, c.fg)
    for i, (title, note, module) in enumerate((
        (t("Dashboard & CLI", "看板与命令行"), t("Local charts and summaries", "本机图表与汇总"), "server/ · commands/"),
        (t("Optional local AI", "可选的本地问答"), t("Ollama + ledger tools", "Ollama 与账本查询工具"), "services/analyst.py"),
        (t("Optional activity MCP", "可选的活动 MCP"), t("Read-only client access", "向客户端提供只读查询"), "services/mcp.py"),
    )):
        x, color = 23 + i * 365, c.colors[i]
        c.arrow(f"M{x+172} 296v34", x + 172, 330, color, "down")
        c.box(x, 340, 344, 123, c.card, 15, c.line)
        c.label(x + 24, 379, title, 22, c.fg, 600)
        c.label(x + 24, 411, note, 19, c.sub)
        c.label(x + 24, 441, module, 18, color, 500, mono=True)
    c.save("architecture")


def analyst(c):
    t = c.loc
    c.begin(406, t("Activity questions and proposed corrections", "活动问答与修改审批"))
    nodes = [
        (26, 287, "ask", t("Your question", "你的问题"), t("Which app took the most time?", "今天哪个应用用得最久？")),
        (384, 315, "model", t("Local model", "本地模型"), t("Ollama selects a tool", "通过 Ollama 选择工具与参数")),
        (770, 324, "tools", t("Python tools", "Python 工具"), t("Read the ledger and total time", "查询账本，计算应用用时")),
    ]
    for i, (x, w, icon, title, desc) in enumerate(nodes):
        c.box(x, 28, w, 139, c.card, 16, c.line)
        c.icon(x + 39, 75, icon, c.colors[i])
        c.label(x + 76, 83, title, 23, c.fg, 600)
        c.label(x + w // 2, 134, desc, 18, c.sub, align="middle")
    c.arrow("M325 96h47", 372, 96, c.blue)
    c.arrow("M711 96h47", 758, 96, c.purple)
    c.arrow("M936 168v23q0 14-14 14H662q-14 0-14-14v-14", 648, 177, c.purple, "up")
    c.label(805, 233, t("Tool result", "查询结果返回模型"), 18, c.purple, 600, "middle")
    c.arrow("M542 168v68q0 14-14 14H292q-12 0-12 12v9", 280, 271, c.mint, "down")
    c.arrow("M542 236q0 14 14 14h272q12 0 12 12v9", 840, 271, c.gold, "down")
    outcomes = [
        (26, "verify", c.mint, t("Answer", "回答"),
         t("Check numbers and flag unsupported values", "程序核对数字，标出缺少依据的数值")),
        (572, "lock", c.gold, t("Optional activity edit", "可选的活动修正"),
         t("Preview, approve or decline. Undo later.", "预览提案，批准或拒绝。批准后仍可撤销。")),
    ]
    for x, icon, color, title, note in outcomes:
        c.box(x, 280, 522, 101, c.card, 16, c.line)
        c.icon(x + 45, 330, icon, color)
        c.label(x + 85, 322, title, 22, color, 600)
        c.label(x + 85, 354, note, 18, c.sub)
    c.save("analyst")


def retrieval(c):
    t = c.loc
    c.begin(305, t("Local search with optional embeddings", "本地混合检索"))
    c.box(26, 92, 206, 121, c.card, 16, c.line)
    c.icon(129, 128, "search", c.mint, False)
    c.label(129, 169, t("Search", "本机检索"), 23, c.fg, 600, "middle")
    c.label(129, 195, t("Text query", "输入关键词或问题"), 18, c.sub, align="middle")
    for i, (y, color, title, note) in enumerate((
        (82, c.blue, t("Keyword matches", "关键词匹配"), t("SQLite FTS5 · BM25", "SQLite FTS5 · BM25")),
        (223, c.purple, t("Optional embeddings", "可选的语义匹配"), t("Cosine similarity", "向量余弦相似度")),
    )):
        c.box(316, y - 55, 320, 110, c.card, 16, c.line)
        c.box(316, y - 34, 5, 68, color, 2)
        c.label(341, y - 8, title, 22, color, 600)
        c.label(341, y + 27, note, 19, c.sub)
        c.arrow(f"M232 152H270V{y}H305", 305, y, color)
        c.arrow(f"M636 {y}H677V{y + (56 if i == 0 else -56)}H709", 709,
                y + (56 if i == 0 else -56), color)
    c.box(719, 63, 375, 179, c.card, 16, c.line)
    c.label(747, 107, t("Rank fusion", "合并排名"), 24, c.fg, 600)
    c.label(747, 137, t("Reciprocal rank fusion (RRF)", "按两路排名计算 RRF 得分"), 19, c.sub)
    for i, w in enumerate((214, 146, 95)):
        y = 157 + i * 22
        c.box(748, y, 310, 11, c.line, 5)
        c.box(748, y, w, 11, c.mint, 5)
    c.save("retrieval")


def display(c, x, y, kind, saved):
    """Draw a fictional code, document or chart window, or a locked display."""
    color = c.mint if saved else c.sub
    c.box(x - 82, y, 164, 88, c.card, 9, c.mint if saved else c.line)
    if kind == "lock":
        c.icon(x, y + 44, "lock", c.sub, False)
        return
    c.box(x - 72, y + 10, 144, 12, c.line, 4)
    for i in range(3):
        c.box(x - 66 + 8 * i, y + 14, 4, 4, c.sub, 2)
    if kind == "chart":
        for i, h in enumerate((12, 25, 21, 38, 30, 45, 37, 22)):
            c.box(x - 64 + 16 * i, y + 75 - h, 11, h, c.blue if i % 3 else color, 3)
    elif kind == "code":
        c.box(x - 70, y + 29, 29, 48, c.line, 4)
        for i, w in enumerate((53, 83, 67, 29)):
            c.box(x - 31 + (10 if 0 < i < 3 else 0), y + 32 + 12 * i, w, 6,
                  (c.purple, c.blue, color, c.purple)[i], 3)
    else:
        c.box(x - 65, y + 31, 43, 43, c.purple, 6, alpha=0.5)
        for i, w in enumerate((77, 64, 71, 42)):
            c.box(x - 11, y + 32 + i * 12, w, 6, c.sub, 3, alpha=0.75)


def screens(c):
    t = c.loc
    c.begin(438, t("Two displays, four sample times", "两块屏幕的四次采样示例"))
    c.path("M204 83H1058", c.line)
    c.arrow("M1058 83h10", 1068, 83, c.sub)
    c.label(37, 55, t("Sample", "采样时刻"), 20, c.sub, 600)
    c.label(37, 159, t("Display A", "屏幕 A"), 22, c.fg, 600)
    c.label(37, 330, t("Display B", "屏幕 B"), 22, c.fg, 600)
    samples = [
        ("09:00:00", ("code", True), ("page", True)),
        ("09:00:30", ("chart", True), ("page", False)),
        ("09:01:00", ("chart", False), ("code", True)),
        ("09:01:30", ("lock", False), ("lock", False)),
    ]
    for i, (stamp, first, second) in enumerate(samples):
        x = 278 + i * 232
        c.label(x, 56, stamp, 21, c.fg, 500, "middle", True)
        c.box(x - 5, 78, 10, 10, c.sub, 5)
        for y, (kind, saved) in ((108, first), (279, second)):
            display(c, x, y, kind, saved)
            status = t("Save frame", "存一帧") if saved else t("Unchanged", "无变化，不再存")
            if kind == "lock":
                status = t("Locked · skip", "锁屏，跳过")
            c.label(x, y + 121, status, 19, c.mint if saved else c.sub, 600, "middle")
    c.path("M35 254H1085", c.line, 1)
    c.save("screens")


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    for language in ("en", "zh"):
        cover(Canvas(language, "dark"))
        for mode in PALETTE:
            canvas = Canvas(language, mode)
            for draw in (architecture, sources, analyst, retrieval, screens):
                draw(canvas)
