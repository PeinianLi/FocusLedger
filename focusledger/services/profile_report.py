"""A self-contained, offline benchmark report. Only controlled labels enter the HTML."""
from __future__ import annotations

import json
from collections import Counter
from html import escape
from statistics import mean

from focusledger.services.profile_bench import FORECAST, CHECKS

NAMES = {
    "mode_7": "近 7 个有效日多数", "mode_28d": "过去 28 天多数", "last_day": "上个有效日",
    "weekday_type": "同为工作日或周末", "sequence": "模型 · 逐日记录", "profile": "模型 · 统计画像",
    "peak": "高峰时段", "family": "主要应用类", "volume": "加权时长档", "dev30": "开发类 ≥30 分",
    "recent_peak": "近期高峰", "recent_family": "近期主要类", "preference": "晚间偏好", "occupation": "职业证据",
    "morning": "早上", "afternoon": "下午", "night": "凌晨", "evening": "晚上",
    "dev": "开发工具", "assistant": "AI 助手", "chat": "通信", "office": "事务", "media": "媒体",
    "games": "游戏", "other": "其他", "browser": "浏览器", "short": "<3h", "medium": "3–6h",
    "long": "≥6h", "yes": "是", "no": "否", "unknown": "未知", "truth": "标准答案",
}


def name(key):
    return escape(NAMES.get(key, key))


def table(head, rows):
    return ('<div class="scroll"><table><thead><tr>' + ''.join(f'<th>{c}</th>' for c in head)
            + '</tr></thead><tbody>' + ''.join('<tr>' + ''.join(f'<td>{c}</td>' for c in row)
            + '</tr>' for row in rows) + '</tbody></table></div>')


def results(metrics, keys):
    out = []
    for model, row in metrics.items():
        parts = [name(model)]
        for k in keys:
            m = row["tasks"][k]
            parts.append(f'{m["correct"]} / {m["n"]}')
        pct = row["accuracy"]
        parts.extend([f'<b>{pct:.1%}</b><div class="bar"><i style="width:{pct:.1%}"></i></div>',
                      f'{row["macro_recall"]:.1%}'])
        out.append(parts)
    return table(["方法"] + [name(k) for k in keys] + ["命中率", "平均类别召回"], out)


def render(folder):
    def read(key):
        return json.loads((folder / (key + ".json")).read_text(encoding="utf8"))

    scores, meta, trials, days = (read(k) for k in ("scores", "manifest", "trials", "days"))
    coverage = meta["coverage"]
    n = meta["holdout"]
    test = trials[-n:]
    methods = scores["held_out"]
    best = max(methods, key=lambda k: methods[k]["accuracy"])
    model = escape(meta["model"] or "无模型")
    cards = [(str(coverage["observed"]), "有记录的过去日期"),
             (str(coverage["eligible"]), "通过质量门槛"),
             (str(scores["targets"]), "可回测日期"), (str(n), "末段共同测试日")]
    body = ''.join(f'<div class="card"><strong>{num}</strong>{desc}</div>' for num, desc in cards)
    html = HEADER + f"""
    <div class="tag">FOCUSLEDGER　 /　 01　　·　　{model}</div>
    <h1>行为记录能预测明天吗？</h1>
    <p>{escape(coverage["first"])} — {escape(coverage["last"])}　 ·　单人回测　 ·　按采集地日期</p>
    <section class="grid">{body}</section>
    <h2>01　预测未见的一天</h2>
    <p>末段 {n} 天，每天四题。每题仅使用当天之前 28 个自然日内、至少 7 个有效日的记录。
    每天独立预测，结束后其记录才可用于下个日期。蓝绿色横条表示所有题目的命中率。</p>
    {results(methods, FORECAST)}
    <p>本轮最高命中率为 <b>{methods[best]["accuracy"]:.1%}</b>（{name(best)}）。平均类别召回先在每题出现的标签间等权，再对四题等权。相邻日期共享部分历史，题数不能视作独立样本数。</p>"""
    if "checks" in scores:
        usage = []
        for key in ("sequence", "profile"):
            ok = [r["usage"][key] for r in test if r["answers"][key]]
            tokens = [v["input_tokens"] for v in ok if v.get("input_tokens") is not None]
            usage.append([name(key), f'{len(ok)} / {n}', f'{mean(tokens):.0f}' if tokens else "—",
                          f'{mean(v["seconds"] for v in ok):.1f} 秒' if ok else "—"])
        control_rows = []
        for idx, title in enumerate(("没有声明", "明确喜欢晚间", "明确不喜欢晚间")):
            selected = [item for item in test if item["control"] == idx]
            if not selected:
                continue
            row = [title]
            for key in ("sequence", "profile"):
                values = [item["answers"][key].get("preference") for item in selected]
                correct = sum(v == item["truth"]["preference"] for v, item in zip(values, selected))
                row.extend([f"{correct} / {len(values)}", values.count("unknown")])
            control_rows.append(row)
        w = Counter(sum(t["answers"]["profile"].get(k)==t["truth"][k] for k in FORECAST)
                    - sum(t["answers"]["sequence"].get(k)==t["truth"][k] for k in FORECAST) for t in test)
        html += f"""
        <p class="note">按日比较，统计画像比逐日记录多答对的有 {sum(v for k,v in w.items() if k>0)} 天，
        持平 {w[0]} 天，更少 {sum(v for k,v in w.items() if k<0)} 天。两种输入保留的信息不同，统计画像已预先计算频数。</p>
        <h2>02　读懂历史与避免过度推断</h2>
        <p>前两列回顾最近 7 个有效日的众数。晚间偏好一题交替使用无声明、明确喜欢、明确不喜欢三种条件。声明为合成对照，职业始终缺少证据。
        “未知”是合法答案。这两题检验遵守证据边界的能力，不代表已核实本人偏好或职业。</p>
        {results(scores["checks"], CHECKS)}
        <h3>模型听懂了模拟的偏好声明吗？</h3>
        {table(["模拟条件", "逐日 · 答对", "答未知", "画像 · 答对", "答未知"], control_rows)}
        <p>没有声明时，回答未知才算正确。明确表达喜好或反感时，回答未知也算错。三组使用不同测试日，不能据此单独归因于措辞。</p>
        {table(["输入方式", "有效输出", "平均输入 tokens", "平均请求耗时"], usage)}
        <p>每次重新发起独立会话。耗时含模型加载及本机等待，失败计错。模型只收到类别、相对天数、星期及对照句。</p>"""
    html += "<h2>03　逐日核对</h2><p>展开日期查看各方法输出。红色表示该题与标准答案不同。完整盲测输入与答案分别保存在 inputs.json 和 gold.json。</p>"
    for i, item in enumerate(test):
        keys = FORECAST + CHECKS if "checks" in scores else FORECAST
        rows = [["标准答案"] + [name(item["truth"][k]) for k in keys]]
        for method in methods:
            pred = item["answers"][method]
            values = []
            for k in keys:
                if k in CHECKS and method not in ("sequence", "profile"):
                    values.append("—")
                else:
                    value = name(pred.get(k, "缺失"))
                    values.append(value if pred.get(k) == item["truth"][k] else f'<em>{value}</em>')
            rows.append([name(method)] + values)
        control = ("无偏好声明", "模拟声明 · 喜欢晚间", "模拟声明 · 不喜欢晚间")[item["control"]]
        html += f'<details><summary>{escape(item["id"])}　 ·　 {control}　 ·　 输入序号 {i}</summary>'
        html += table(["方法"]+[name(k) for k in keys], rows) + "</details>"
    other = sum(t["truth"]["family"]=="other" for t in trials)
    html += f"""
    <h2>04　全部可回测日期的规则基线</h2>
    {results(scores["all_baselines"], FORECAST)}
    <p>应用按进程类型粗分，“其他”在 {other}/{len(trials)} 个测试日占比最高。浏览器内容、具体工作目的和生产力均无法由这些标签确定。开发工具包括终端和 Codex。四个时段从当地零点起每 6 小时分组。加权时长分为不足 3 小时、3 至不足 6 小时、至少 6 小时。</p>
    <h2>05　本人确认</h2>
    <p>先独立思考以下问题，再用下方统计对照。答案只在本页内存中，可下载后另存。自评不进入上面的自动得分。</p>
    <form id="review">
    <label>更愿意在哪个时段做需要集中精力的工作？<select name="preferred_period">
    <option>不确定</option><option>凌晨</option><option>早上</option><option>下午</option><option>晚上</option><option>没有固定偏好</option></select></label>
    <label>近一个月最重要的项目是什么？<input name="project" maxlength="150" autocomplete="off"></label>
    <label>有什么工作没有被这台电脑记录？<input name="blind_spots" maxlength="180" autocomplete="off"></label>
    <button type="button" id="save">下载本人标注 JSON</button></form>
    <details><summary>查看近 7 个有效日的加权分钟</summary>
    {table(["日期", "凌晨", "早上", "下午", "晚上", "总计"], [[escape(r["day"]), *[r["periods"][t] for t in ("night","morning","afternoon","evening")], r["minutes"]] for r in days[-7:]])}</details>
    <h2>06　样本边界</h2>
    <p>首末记录之间缺失 {coverage["missing"]} 个自然日，无记录的日子不算零。已跳过 {coverage["observed"]-coverage["eligible"]} 个日期。
    每日最少 {meta["min_coverage"]} 分钟前台与已知注意力重叠、{meta["min_effective"]} 加权分钟。重叠冲突秒数 {coverage["conflicts_removed"]}。
    排除当天、空闲未知片段和歧义时区。结果仅涵盖满足条件的已观测日。请勿公开此文件或同目录数据。</p>
    <footer>FOOTPRINTS v1　 ·　 {escape(meta["data_fingerprint"][:16])}　 ·　 离线报告</footer>
    <script>
    document.querySelector('#save').onclick=()=>{{
      const labels=Object.fromEntries(new FormData(document.querySelector('#review')));
      const blob=new Blob([JSON.stringify({{fingerprint:"{escape(meta["data_fingerprint"])}",labels}},null,2)],{{type:"application/json"}});
      const a=document.createElement('a');a.href=URL.createObjectURL(blob);a.download='profile-review.json';a.click();
      setTimeout(()=>URL.revokeObjectURL(a.href),1000);
    }};
    </script></main></html>"""
    (folder / "report.html").write_text(html, encoding="utf8")


HEADER = """<!doctype html><html lang="zh-CN"><meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; form-action 'none'">
<title>FocusLedger · 个人行为评测</title><style>
*{box-sizing:border-box}body{margin:0;background:#f3f6f7;color:#163043;font:15px/1.75 'Segoe UI','Microsoft YaHei',sans-serif}
main{max-width:1140px;margin:3em auto;padding:0 4%}h1{font-size:clamp(26px,4vw,45px);letter-spacing:-1px;margin:12px 0}
h2{font-size:21px;margin:42px 0 8px}p,footer{color:#456174}.tag,summary,b{color:#006962;font-weight:650}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(145px,1fr));gap:12px}.card{padding:16px 20px;background:#102e42;color:#bcd7dd;border-radius:11px}
strong{display:block;color:#fff;font-size:33px}.scroll{overflow-x:auto;border-radius:10px}table{border-collapse:collapse;width:100%;white-space:nowrap;background:white;text-align:right;font-variant-numeric:tabular-nums}
th,td{padding:12px 14px;border-bottom:1px solid #e3eaec}th{background:#deebed;font-size:13px}td:first-child,th:first-child{text-align:left}
.bar{background:#e4ecef;width:80px;margin-left:auto}.bar i{display:block;height:5px;background:#048577}
.note{background:#e2f4f0;padding:14px;border-left:4px solid #008575}em{color:#ac391d;font-style:normal}
details{background:white;border-radius:8px;padding:9px 16px;margin:7px 0}summary,button{cursor:pointer}
form{padding:20px;background:white;border-radius:10px}label{display:block;margin:0 0 12px}input,select{width:100%;padding:10px;border:1px solid #cedde3;border-radius:5px}
button{background:#036b64;color:white;border:none;padding:12px 20px;border-radius:7px}footer{margin:40px 0;font-size:12px}</style><main>"""
