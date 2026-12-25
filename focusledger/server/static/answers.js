/* FocusLedger: Safe answer rendering, proposals, history controls and request helpers. */
(function () {
  "use strict";

  const { useState, useEffect } = React;
  const html = htm.bind(React.createElement);
  const { fmtCount } = window.FocusLedgerUI.timeline;

  // ---------- analyst ----------
  var SUGGESTED_QUESTIONS = [
    "我有记录的最近 7 天，时间主要花在了哪些类别和应用上？",
    "一天里我通常哪几个小时最专注？",
    "把最近 7 个有记录的日子和再往前 7 个有记录的日子对比，游戏时间和有效时间有什么变化？",
    "我有记录的最后一天都做了什么？哪段时间最专注？"
  ];
  var INLINE_TOKEN = /(\*\*[^*]+\*\*|\x60[^\x60]+\x60|\b\d{4}-\d{2}-\d{2}\b)/g;
  function openDay(onDate, day) { return function () { onDate(day); }; }

  // Bold, code and dates inside one line of an answer. A tracked date becomes
  // a link that opens that day in the report above.
  function inlineMarkdown(text, ctx, key) {
    var out = [], last = 0, n = 0, m;
    INLINE_TOKEN.lastIndex = 0;
    while ((m = INLINE_TOKEN.exec(text))) {
      if (m.index > last) out.push(text.slice(last, m.index));
      var tok = m[0], k = key + "-" + (n++);
      if (tok.slice(0, 2) === "**") out.push(html`<strong key=${k}>${tok.slice(2, -2)}</strong>`);
      else if (tok.charAt(0) === "\x60") out.push(html`<code key=${k}>${tok.slice(1, -1)}</code>`);
      else if (ctx.onDate && ctx.dates.indexOf(tok) >= 0) {
        out.push(html`<button key=${k} type="button" className="date-link" title="Open this day in the report"
          onClick=${openDay(ctx.onDate, tok)}>${tok}</button>`);
      } else out.push(tok);
      last = INLINE_TOKEN.lastIndex;
    }
    if (last < text.length) out.push(text.slice(last));
    return out;
  }

  // The few Markdown blocks local models actually produce. Built as React
  // elements, never as HTML strings, so an answer cannot inject markup.
  function Markdown(props) {
    var ctx = { onDate: props.onDate, dates: props.dates || [] };
    var lines = String(props.text || "").split(/\r?\n/);
    var isRow = function (l) { return /^\s*\|.*\|\s*$/.test(l); };
    var isItem = function (l) { return /^\s*([-*]|\d+\.)\s+/.test(l); };
    var isHead = function (l) { return /^\s*#{1,6}\s/.test(l); };
    var blocks = [], i = 0;
    while (i < lines.length) {
      var line = lines[i];
      if (!line.trim()) { i++; continue; }
      if (isRow(line)) {
        var rows = [];
        while (i < lines.length && isRow(lines[i])) { rows.push(lines[i]); i++; }
        var cells = rows.filter(function (r) { return !/^\s*\|[\s:|-]+\|\s*$/.test(r); })
          .map(function (r) { return r.trim().slice(1, -1).split("|").map(function (c) { return c.trim(); }); });
        blocks.push({ type: "table", head: cells[0] || [], body: cells.slice(1) });
      } else if (isHead(line)) {
        blocks.push({ type: "h", text: line.replace(/^\s*#+\s*/, "") }); i++;
      } else if (/^\s*(-{3,}|\*{3,})\s*$/.test(line)) {
        blocks.push({ type: "hr" }); i++;
      } else if (isItem(line)) {
        var ordered = /^\s*\d+\./.test(line), items = [];
        while (i < lines.length && isItem(lines[i])) { items.push(lines[i].replace(/^\s*([-*]|\d+\.)\s+/, "")); i++; }
        blocks.push({ type: ordered ? "ol" : "ul", items: items });
      } else {
        var para = [line]; i++;
        while (i < lines.length && lines[i].trim() && !isRow(lines[i]) && !isItem(lines[i]) && !isHead(lines[i])) {
          para.push(lines[i]); i++;
        }
        blocks.push({ type: "p", text: para.join("\n") });
      }
    }
    return html`<div className="answer">
      ${blocks.map(function (b, bi) {
        var k = "b" + bi;
        if (b.type === "h") return html`<h4 key=${k}>${inlineMarkdown(b.text, ctx, k)}</h4>`;
        if (b.type === "hr") return html`<hr key=${k} />`;
        if (b.type === "p") return html`<p key=${k}>${inlineMarkdown(b.text, ctx, k)}</p>`;
        if (b.type === "ul" || b.type === "ol") {
          var items = b.items.map(function (t, ii) { return html`<li key=${ii}>${inlineMarkdown(t, ctx, k + "-" + ii)}</li>`; });
          return b.type === "ol" ? html`<ol key=${k}>${items}</ol>` : html`<ul key=${k}>${items}</ul>`;
        }
        return html`<div className="answer-table" key=${k}><table>
          <thead><tr>${b.head.map(function (c, ci) { return html`<th key=${ci}>${inlineMarkdown(c, ctx, k + "h" + ci)}</th>`; })}</tr></thead>
          <tbody>${b.body.map(function (r, ri) {
            return html`<tr key=${ri}>${r.map(function (c, ci) { return html`<td key=${ci}>${inlineMarkdown(c, ctx, k + "r" + ri + "c" + ci)}</td>`; })}</tr>`;
          })}</tbody>
        </table></div>`;
      })}
    </div>`;
  }

  function ToolCallRow(props) {
    var c = props.call;
    var args = Object.keys(c.arguments || {}).map(function (k) { return k + "=" + c.arguments[k]; }).join(", ");
    var failed = !!(c.result && c.result.error);
    return html`<details className=${"tool-call" + (failed ? " failed" : "")}>
      <summary>
        <span className="tc-name">${c.name}</span><span className="tc-args">(${args})</span>
        <span className="tc-time">${failed ? "error · " : ""}${(c.seconds || 0).toFixed(1)}s</span>
      </summary>
      <pre className="tc-json">${JSON.stringify(c.result, null, 2)}</pre>
    </details>`;
  }

  // Small helpers for the JSON POSTs the analyst panel sends. The server only
  // accepts JSON bodies, which is what keeps other sites from posting here.
  function postJson(url, body) {
    return fetch(url, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body || {})
    }).then(jsonResponse);
  }
  function jsonResponse(response) {
    return response.json().then(function (payload) {
      if (response.status === 403 && payload.error === "unexpected origin") {
        throw new Error("看板拒绝了请求来源。请从新版看板的本机地址打开，旧托盘需重启后生效。");
      }
      if (!response.ok) throw new Error(payload.error || "HTTP " + response.status);
      return payload;
    });
  }
  function readFlag(key) { try { return window.localStorage.getItem(key) === "1"; } catch (e) { return false; } }
  function writeFlag(key, on) { try { window.localStorage.setItem(key, on ? "1" : "0"); } catch (e) {} }

  function ProposalPreview(props) {
    var p = props.preview || {}, action = props.action;
    if (action === "mark_absent") {
      return html`<div className="pp">
        ${p.marked_hours} h marked on ${p.date} · ${p.stretches} stretch(es) ${p.from}–${p.to}
        ${p.effective_hours_before != null
          ? html`<div>effective time ${p.effective_hours_before} h → <b>${p.effective_hours_after} h</b></div>` : null}
        ${(p.app_hours_inside || []).length ? html`<div className="pp-apps">inside: ${p.app_hours_inside.map(function (a) {
          return a.app + " " + a.hours + " h"; }).join(" · ")}</div>` : null}
      </div>`;
    }
    if (action === "correct_category") {
      var recent = p.last_7_tracked_days || {};
      var cats = Object.keys(recent.current_categories || {}).map(function (k) {
        return k + " " + recent.current_categories[k] + " h"; }).join(" · ");
      return html`<div className="pp">
        最近 7 个有记录日匹配 ${recent.matching_hours || 0} 小时${cats ? " · 原分类 " + cats : ""}
        <div>批准后将按此规则重新解读历史和今后的活动。已标记的离开时段优先。</div>
        ${p.replaces_correction ? html`<div>replaces your earlier correction: ${p.replaces_correction}</div>` : null}
      </div>`;
    }
    return html`<pre className="tc-json">${JSON.stringify(p, null, 2)}</pre>`;
  }

  // A change the model proposed. Nothing is written until Approve; an applied
  // change can be undone from the same card. Its status lives in the panel,
  // so folding the run away and back does not lose it.
  function ProposalCard(props) {
    var proposal = props.proposal;
    var busyState = useState(false); var busy = busyState[0], setBusy = busyState[1];
    var errState = useState(null); var error = errState[0], setError = errState[1];

    function act(promise, after) {
      setBusy(true); setError(null);
      promise.then(function (payload) { after(payload); if (props.onChanged) props.onChanged(); })
        .catch(function (e) { setError(String(e.message || e)); })
        .finally(function () { setBusy(false); });
    }
    function decide(decision) {
      act(postJson("/api/analyst/proposals/" + proposal.id, { decision: decision }), props.onUpdate);
    }
    function undo() {
      act(postJson("/api/changes/" + proposal.change_id + "/undo", {}), function () {
        props.onUpdate(Object.assign({}, proposal, { status: "undone" }));
      });
    }
    var status = proposal.status;
    return html`<div className=${"proposal " + status}>
      <div className="pp-head">
        <span className=${"pill " + (status === "applied" ? "good" : "warn")}>${
          status === "pending" ? "needs your approval" : status === "applying" ? "applying" : status}</span>
        <span className="pp-summary">${proposal.summary}</span>
      </div>
      <${ProposalPreview} action=${proposal.action} preview=${proposal.preview} />
      ${status === "applied" && proposal.action === "correct_category" && proposal.preview && proposal.preview.scope === "process"
        ? html`<div className="pp">已核验进程规则 · ${proposal.preview.pattern} → ${proposal.preview.new_category}。重新查询可查看最新统计。</div>` : null}
      <div className="pp-actions">
        ${status === "pending" ? html`<span>
          <button type="button" className="btn on" disabled=${busy} onClick=${function () { decide("approve"); }}>Approve</button>
          <button type="button" className="btn" disabled=${busy} onClick=${function () { decide("dismiss"); }}>Dismiss</button>
        </span>` : null}
        ${status === "applied" && proposal.change_id ? html`<button type="button" className="btn" disabled=${busy}
          onClick=${undo}>Undo</button>` : null}
        ${status === "undone" ? html`<span className="hint">undone · your data is back as it was</span>` : null}
        ${status === "dismissed" ? html`<span className="hint">dismissed · nothing was changed</span>` : null}
      </div>
      ${error ? html`<div className="error-banner">${error}</div>` : null}
    </div>`;
  }

  // Every change made on your behalf, kept in the database, so one can still
  // be undone after the page that approved it is gone.
  function ChangeLog(props) {
    var lState = useState(null); var list = lState[0], setList = lState[1];
    var busyState = useState(null); var busy = busyState[0], setBusy = busyState[1];
    var errState = useState(null); var error = errState[0], setError = errState[1];
    useEffect(function () {
      var alive = true;
      fetch("/api/changes", { cache: "no-store" })
        .then(function (r) { if (!r.ok) throw new Error("HTTP " + r.status); return r.json(); })
        .then(function (payload) { if (alive) setList(payload.changes || []); })
        .catch(function () {});
      return function () { alive = false; };
    }, [props.refreshKey]);
    if (!list || !list.length) return null;

    function undo(id) {
      setBusy(id); setError(null);
      postJson("/api/changes/" + id + "/undo", {})
        .then(function () { props.onUndone(id); })
        .catch(function (e) { setError(String(e.message || e)); })
        .finally(function () { setBusy(null); });
    }
    var active = list.filter(function (c) { return !c.undone_at; }).length;
    return html`<details className="changes">
      <summary>Changes made for you · ${active} active${list.length > active ? " · " + (list.length - active) + " undone" : ""}</summary>
      ${list.map(function (c) {
        return html`<div key=${c.id} className=${"change-row" + (c.undone_at ? " undone" : "")}>
          <span className="when">${new Date(c.created_at).toLocaleString([], { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" })}</span>
          <span className="what">${c.summary}</span>
          ${c.undone_at ? html`<span className="hint">undone</span>`
            : html`<button type="button" className="btn" disabled=${busy === c.id} onClick=${function () { undo(c.id); }}>Undo</button>`}
        </div>`;
      })}
      ${error ? html`<div className="error-banner">${error}</div>` : null}
    </details>`;
  }

  function MemoryPanel(props) {
    var o = useState(false); var open = o[0], setOpen = o[1];
    var d = useState(null); var data = d[0], setData = d[1];
    var s = useState(null); var editing = s[0], setEditing = s[1];
    var t = useState(""); var text = t[0], setText = t[1];
    var f = useState("notes"); var file = f[0], setFile = f[1];
    var b = useState(false); var busy = b[0], setBusy = b[1];
    var e = useState(""); var error = e[0], setError = e[1];
    useEffect(function () {
      if (!open) return;
      var alive = true;
      fetch("/api/memory", { cache: "no-store" }).then(jsonResponse)
        .then(function (payload) { if (alive) setData(payload); })
        .catch(function (err) { if (alive) setError(String(err.message || err)); });
      return function () { alive = false; };
    }, [open, props.version]);

    function edit(entry) {
      setEditing(entry); setText(entry ? entry.text : ""); setFile(entry ? entry.file : "notes");
    }
    function change(promise) {
      setBusy(true); setError("");
      promise.then(function () { edit(null); props.onChanged(); })
        .catch(function (err) { setError(String(err.message || err)); props.onChanged(); })
        .finally(function () { setBusy(false); });
    }
    function save(event) {
      event.preventDefault();
      if (!text.trim() || busy) return;
      change(postJson("/api/memory", editing ? { id: editing.id, text: text, expected: editing }
                                             : { file: file, text: text }));
    }
    function forget(entry) {
      change(fetch("/api/memory/" + encodeURIComponent(entry.id), { method: "DELETE",
        headers: { "Content-Type": "application/json" }, body: JSON.stringify({ expected: entry })
      }).then(jsonResponse));
    }
    return html`<details className="changes" onToggle=${function (ev) { setOpen(ev.currentTarget.open); }}>
      <summary>Memory</summary>
      ${open && data && data.enabled ? html`<div className="memory-panel">
        <code>${data.path}</code>
        ${data.files.map(function (name) {
          return html`<section key=${name}><h4>${name}.md</h4>
            ${data.entries.filter(function (entry) { return entry.file === name; }).map(function (entry) {
              return html`<div key=${entry.id} className="memory-entry">
                <span>${entry.text}</span>
                <button className="btn" disabled=${busy} onClick=${function () { edit(entry); }}>Edit</button>
                <button className="btn" disabled=${busy} onClick=${function () { forget(entry); }}>Delete</button>
              </div>`;
            })}
          </section>`;
        })}
        <form className="ask-row" onSubmit=${save}>
          <select className="date-select" aria-label="Memory file" value=${file} disabled=${busy || !!editing}
            onChange=${function (ev) { setFile(ev.target.value); }}>
            ${data.files.map(function (name) { return html`<option key=${name} value=${name}>${name}.md</option>`; })}
          </select>
          <textarea rows="1" aria-label="Memory text" placeholder="Memory text" maxLength="300" value=${text}
            disabled=${busy} onChange=${function (ev) { setText(ev.target.value); }}></textarea>
          <button className="btn" disabled=${busy || !text.trim()}>${editing ? "Save" : "Add"}</button>
          ${editing ? html`<button className="btn" type="button" disabled=${busy} onClick=${function () { edit(null); }}>Cancel</button>` : null}
        </form>
      </div>` : data && !data.enabled ? html`<p className="hint">Memory is disabled in config.</p>` : null}
      ${error ? html`<div className="error-banner">${error}</div>` : null}
    </details>`;
  }

  function Thinking(props) {
    var thinking = props.thinking || [];
    if (!thinking.length) return null;
    var chars = thinking.reduce(function (a, t) { return a + t.length; }, 0);
    return html`<details className="thinking" open=${props.running}>
      <summary>Thinking · ${thinking.length} step${thinking.length === 1 ? "" : "s"} · ${fmtCount(chars)} chars</summary>
      ${thinking.map(function (t, i) { return html`<pre key=${i} className="thought">${t}</pre>`; })}
    </details>`;
  }

  function MailAnswer(props) {
    var job = props.job;
    var rows = job.items || [];
    return html`<section className="mail-answer">
      ${rows.filter(function (item) { return item.schedule; }).map(function (item) {
        return html`<details key=${item.id} open><summary>原文中的日期和事项 [${item.id}]</summary>
          ${item.schedule.map(function (pair,i) {
            return html`<div className="mail-date" key=${i}><b>${pair.date}</b><span>${pair.event}</span></div>`;
          })}
        </details>`;
      })}
      <div className="mail-summary"><${Markdown} text=${job.answer} /></div>
      ${rows.some(function (r) { return r.references && r.references.length; }) ? html`<details>
        <summary>核对原文中的编号和时限</summary>
        ${rows.map(function (r) { return (r.references || []).map(function (line, i) {
          return html`<p key=${r.id+"-"+i}><b>[${r.id}]</b> ${line}</p>`;
        }); })}
      </details>` : null}
      ${job.mode === "cached" ? html`<a className="fl-link" href="#privacy">查看邮件权限 →</a>` : null}
      ${job.excerpt ? html`<details><summary>原文片段 · 已过滤常见网址和邮箱地址</summary><p>${job.excerpt}</p></details>` : null}
      ${job.scope ? html`<p className="mail-scope">${job.scope} 模型可能误读，请核对日期、审批结论和待办事项。</p>` : null}
      ${rows.length ? html`<details open>
        <summary>核对邮件来源 · ${rows.length} 封</summary>
        <div className="mail-items">
          ${rows.map(function (item) {
            return html`<div className="mail-item" key=${item.id}>
              <span>[${item.id}]</span><div><b>${item.subject}</b>
              <small>${item.time.replace("T"," ")} · ${item.alias} · ${item.direction==="sent"?"发给":"来自"} ${item.person}${item.related?" · 相关旧通知":""}</small></div>
              <button className="btn" disabled=${props.busy} onClick=${function () { props.read(job.id,item.id); }}>读这封</button>
            </div>`;
          })}
        </div>
      </details>` : null}
    </section>`;
  }

  function ScreenReview(props) {
    var report = props.review;
    if (report.notice) return html`<div className="warn-note">${report.notice} <a href="#privacy">查看权限</a></div>`;
    return html`<section className="screen-recap" aria-label="本机画面回顾">
      <div className="screen-recap-top"><b>画面里有什么</b><small>${report.range} · 抽样 ${report.sampled} 张</small></div>
      ${report.summary.split("\n").map(function (line, i) { return html`<p key=${i}>${line}</p>`; })}
      <details><summary>核对 ${report.moments.length} 条画面线索</summary>
        ${report.moments.map(function (m, i) { return html`<div className="screen-moment" key=${i}>
          <small>${m.time} · 屏 ${m.screen}</small><span>${m.text}</span></div>`; })}
      </details>
      <small>${report.model} · 画面只说明当时屏幕上有什么，不能证明持续观看或完成了任务。解读临时显示 10 分钟。</small>
    </section>`;
  }

  function AnalystRun(props) {
    var job = props.job;
    var running = job.status === "running";
    var cState = useState(!!props.collapsed); var collapsed = cState[0], setCollapsed = cState[1];
    // Preserve manually expanded turns when older pages are prepended.
    var shown = running || !collapsed;
    return html`<article className=${"run" + (running ? " running" : "") + (shown ? "" : " collapsed")}>
      <button type="button" className="run-q" aria-expanded=${shown}
        onClick=${function () { if (!running) setCollapsed(!collapsed); }}>${job.question}</button>
      ${shown ? html`<div>
      <${Thinking} thinking=${job.thinking} running=${running} />
      ${job.screen && (job.screen.notice || props.screenAllowed) ? html`<${ScreenReview} review=${job.screen}/>` : null}
      ${(job.tool_calls || []).length ? html`<div className="run-tools">
        <div className="hint">${job.tool_mode === "local" ? "本机计算依据 · 展开查看" : "查询依据 · 展开查看"}</div>
        ${job.tool_calls.map(function (c, i) { return html`<${ToolCallRow} key=${i} call=${c} />`; })}
      </div>` : null}
      ${running ? html`<div className="run-wait"><span className="spinner"></span>
        ${job.screen_progress ? (job.screen_progress.done === job.screen_progress.total ? "正在整理各时段的画面线索" : "本机看图中 · " + job.screen_progress.done + "/" + job.screen_progress.total) : job.model + ((job.tool_calls || []).length ? " 正在核对记录" : " 正在阅读问题")} · ${Math.round(job.elapsed_seconds || 0)}s</div>` : null}
      ${job.status === "error" ? html`<div className="error-banner">${job.error}</div>` : null}
      ${job.status === "done" ? html`<div>
        ${job.mail ? html`<${MailAnswer} job=${job} read=${props.onReadMail} busy=${props.busy}/>`
          : html`<${Markdown} text=${job.answer || "(no answer)"} onDate=${props.onDate} dates=${props.dates} />`}
        ${(job.ungrounded_numbers || []).length ? html`<div className="warn-note">
          These numbers appear in no tool result, so the model may have computed or invented them:
          ${" " + job.ungrounded_numbers.join(", ")}</div>` : null}
        ${(job.memory_changes || []).map(function (change) {
          var label = { add: "Remembered", update: "Updated memory", delete: "Forgot" }[change.op];
          return html`<div key=${change.id} className="memory-note">
            <span className="pill">${label}</span> ${change.after_text || change.before_text}
            ${change.undone_at ? html`<span className="hint">undone</span>` : html`<button className="btn"
              onClick=${function () { props.onUndoMemory(change.id); }}>Undo</button>`}
          </div>`;
        })}
        ${(job.memory_notices || []).map(function (notice, i) { return html`<div key=${i} className="warn-note">${notice}</div>`; })}
        ${job.restored ? html`<div className="run-meta">${job.model} · ${new Date(job.created_at).toLocaleString()}</div>`
          : html`<div className="run-meta">
          ${job.mail ? "只读邮件查询" : job.tool_mode === "local" ? (job.screen && job.screen.model ? "本机看图 · " + job.screen.model : job.model) : job.model + " · " + job.tool_mode + " tool calls · " + (job.tool_calls || []).length + " lookups"} · ${Math.round(job.elapsed_seconds || 0)}s
          ${(job.corrections || []).map(function (c, i) {
            return html`<span key=${i} className="pill warn" title=${c}>sent back once</span>`;
          })}
          ${job.stop_reason === "round_limit" ? html`<span className="pill warn">stopped at the round limit</span>` : null}
        </div>`}
      </div>` : null}
      ${(job.proposals || []).map(function (p) {
        return html`<${ProposalCard} key=${p.id} proposal=${p} onUpdate=${props.onProposal}
          onChanged=${props.onChanged} />`;
      })}
      </div>` : null}
    </article>`;
  }

  window.FocusLedgerUI.answers = Object.freeze({
    AnalystRun, ChangeLog, MemoryPanel, SUGGESTED_QUESTIONS, jsonResponse, postJson, readFlag,
    writeFlag,
  });
})();
