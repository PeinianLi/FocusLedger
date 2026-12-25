/* FocusLedger: Report tables, detail panels and date navigation. */
(function () {
  "use strict";

  const { useMemo } = React;
  const html = htm.bind(React.createElement);
  const { STATE_ORDER, STATE_LABEL, STATE_COLOR, CATEGORY_COLOR, SESSION_MIN, fmtDur, fmtDurLong, clock, overlap, fmtWeight, fmtBytes, fmtCount, appColorOf, Swatch } = window.FocusLedgerUI.timeline;

  function Sessions(props) {
    var d = props.d, onGo = props.onGo;
    if (!d.sessions.length) return html`<div className="muted-note">no deep-work session of ${SESSION_MIN} min or longer</div>`;
    var maxDur = Math.max.apply(null, d.sessions.map(function (s) { return s.end - s.start; }));
    return html`<div className="sessions">
      ${d.sessions.map(function (s, i) {
        var dom = null, best = 0;
        d.procRuns.forEach(function (r) { var o = overlap(s.start, s.end, r.start_min, r.end_min); if (o > best) { best = o; dom = r.process; } });
        return html`<button className="sess-row" key=${i} type="button" onClick=${function () { onGo(s); }}>
          <span className="range">${clock(s.start)} – ${clock(s.end)}</span>
          <span className="sess-bar"><i style=${{ width: ((s.end - s.start) / maxDur * 100) + "%" }}></i></span>
          <span className="figs"><b>${fmtDur((s.end - s.start) * 60)}</b><span> · eff ${fmtDur(s.eff)}</span></span>
          <span className="app">${dom ? html`<${Swatch} color=${appColorOf(d, dom)} /><span className="txt">${dom}</span>` : null}</span>
        </button>`;
      })}
    </div>`;
  }

  function RangePanels(props) {
    var d = props.d, view = props.view, setHoverApp = props.setHoverApp;
    var whole = Math.abs(view.start - d.domain.start) < 0.01 && Math.abs(view.end - d.domain.end) < 0.01;
    var rangeTxt = whole ? "// full day" : "// " + clock(view.start) + "–" + clock(view.end);

    var stateSec = useMemo(function () {
      var acc = {}; STATE_ORDER.forEach(function (s) { acc[s] = 0; });
      d.attSegs.forEach(function (s) { var o = overlap(s.start_min, s.end_min, view.start, view.end); if (o > 0) acc[s.state] += o * 60; });
      return acc;
    }, [d.attSegs, view]);

    var appStats = useMemo(function () {
      var acc = {};
      d.actSegs.forEach(function (s) {
        var o = overlap(s.start_min, s.end_min, view.start, view.end); if (o <= 0) return;
        var a = Math.max(s.start_min, view.start), b = Math.min(s.end_min, view.end);
        var st = acc[s.process] || (acc[s.process] = { process: s.process, raw: 0, eff: 0 });
        st.raw += o * 60;
        d.attSegs.forEach(function (at) {
          if (at.weight <= 0) return;
          var o2 = overlap(a, b, at.start_min, at.end_min);
          if (o2 > 0) st.eff += o2 * 60 * at.weight;
        });
      });
      return Object.keys(acc).map(function (k) { return acc[k]; })
        .filter(function (r) { return r.raw > 0; })
        .sort(function (x, y) { return y.raw - x.raw; }).slice(0, 8);
    }, [d.actSegs, d.attSegs, view]);

    var sum = STATE_ORDER.reduce(function (a, s) { return a + stateSec[s]; }, 0);
    var maxRaw = appStats.length ? appStats[0].raw : 1;

    return html`<div>
      <section className="panel">
        <header><h2>State Breakdown <span>${rangeTxt}</span></h2></header>
        ${sum <= 0 ? html`<div className="muted-note">no attention samples in this range</div>` : html`<div>
          <div className="stack">
            ${STATE_ORDER.filter(function (s) { return stateSec[s] > 0; }).map(function (s) {
              return html`<div key=${s} style=${{ flex: (stateSec[s] / sum) + " 0 0", background: STATE_COLOR[s], opacity: s === "unknown" ? 0.6 : 0.92 }} title=${STATE_LABEL[s] + " · " + fmtDur(stateSec[s])}></div>`;
            })}
          </div>
          <div className="breakdown-grid">
            ${STATE_ORDER.filter(function (s) { return stateSec[s] > 0; }).map(function (s) {
              return html`<div className="bd-item" key=${s}>
                <${Swatch} color=${STATE_COLOR[s]} />
                <span className="bd-name">${STATE_LABEL[s]}</span>
                <span className="bd-val">${fmtDur(stateSec[s])}</span>
                <span className="bd-pct">${Math.round(stateSec[s] / sum * 100)}%</span>
              </div>`;
            })}
          </div>
        </div>`}
      </section>

      <section className="panel">
        <header>
          <h2>Applications <span>${rangeTxt} · raw vs effective</span></h2>
          <div className="hint">bright = effective · faded = raw · hover to highlight its lane</div>
        </header>
        ${!appStats.length ? html`<div className="muted-note">no application activity in this range</div>` : html`<div className="rank">
          ${appStats.map(function (r) {
            var color = appColorOf(d, r.process);
            return html`<div className="rank-row" key=${r.process}
              onMouseEnter=${function () { setHoverApp(r.process); }}
              onMouseLeave=${function () { setHoverApp(null); }}>
              <div className="name" title=${r.process}>${r.process}</div>
              <div className="rank-bar">
                <div className="raw" style=${{ width: (r.raw / maxRaw * 100) + "%", background: color }}></div>
                <div className="eff" style=${{ width: (Math.min(r.eff, r.raw) / maxRaw * 100) + "%", background: color }}></div>
              </div>
              <div className="figs"><b>${fmtDur(r.eff)}</b><span> / ${fmtDur(r.raw)}</span></div>
            </div>`;
          })}
        </div>`}
      </section>
    </div>`;
  }

  function CategoryPanel(props) {
    var d = props.d, view = props.view;
    var scoped = useMemo(function () {
      var acc = {};
      (d.catSegs || []).forEach(function (s) {
        var o = overlap(s.start_min, s.end_min, view.start, view.end);
        if (o > 0) acc[s.category] = (acc[s.category] || 0) + o * 60;
      });
      return acc;
    }, [d.catSegs, view]);

    var entries = Object.keys(scoped).map(function (k) { return [k, scoped[k]]; })
      .filter(function (e) { return e[1] > 0; })
      .sort(function (a, b) { return b[1] - a[1]; });
    var sum = entries.reduce(function (a, e) { return a + e[1]; }, 0);
    var whole = Math.abs(view.start - d.domain.start) < 0.01 && Math.abs(view.end - d.domain.end) < 0.01;

    return html`<section className="panel">
      <header>
        <h2>Categories <span>${whole ? "// full day" : "// " + clock(view.start) + "–" + clock(view.end)}</span></h2>
        <div className="hint">what the time was actually spent on</div>
      </header>
      ${!entries.length
        ? html`<div className="muted-note">nothing classified in this range</div>`
        : html`<div>
            <div className="stack">
              ${entries.map(function (e) {
                return html`<div key=${e[0]} title=${(d.categoryLabels[e[0]] || e[0]) + " · " + fmtDur(e[1])}
                  style=${{ flex: (e[1] / sum) + " 0 0", background: CATEGORY_COLOR[e[0]] || CATEGORY_COLOR.unknown, opacity: 0.9 }}></div>`;
              })}
            </div>
            <div className="cat-legend">
              ${entries.map(function (e) {
                return html`<span className="item" key=${e[0]}>
                  <span className="swatch" style=${{ background: CATEGORY_COLOR[e[0]] || CATEGORY_COLOR.unknown }}></span>
                  ${d.categoryLabels[e[0]] || e[0]}
                  <span className="val">${fmtDur(e[1])} · ${Math.round(e[1] / sum * 100)}%</span>
                </span>`;
              })}
            </div>
          </div>`}
    </section>`;
  }

  function DeliverablePanel(props) {
    var block = props.d.deliverables;
    var attributed = block.attributed || [], stalled = block.stalled || [], tasks = block.open_tasks || [];
    if (!attributed.length && !stalled.length && !tasks.length) {
      return html`<section className="panel">
        <header><h2>Deliverables <span>// what actually moved</span></h2></header>
        <div className="muted-note">
          No deliverables yet. Create one so time can be attributed to real work:
          <br />focusledger deliverable add "Ship MVP" --keywords focusledger
        </div>
      </section>`;
    }
    var max = attributed.length ? attributed[0].seconds : 1;
    return html`<section className="panel">
      <header>
        <h2>Deliverables <span>// what actually moved</span></h2>
        <div className="hint">bar = time · figure = effective</div>
      </header>
      <div className="dl-list">
        ${attributed.map(function (item) {
          return html`<div className="dl-row" key=${item.id}>
            <div className="title">${item.title}</div>
            <div className="figs"><b>${fmtDur(item.effective_seconds)}</b><span> / ${fmtDur(item.seconds)}</span></div>
            <div className="bar"><i style=${{ width: (item.seconds / max * 100) + "%" }}></i></div>
            <div className="meta">
              ${item.due_date ? "due " + item.due_date + " · " : ""}priority ${item.priority}
            </div>
          </div>`;
        })}
        ${stalled.map(function (item) {
          return html`<div className="dl-row" key=${item.id}>
            <div className="title">${item.title}</div>
            <div className="figs"><span className="pill warn">no time today</span></div>
            ${item.due_date ? html`<div className="meta">due ${item.due_date}</div>` : null}
          </div>`;
        })}
      </div>
      ${tasks.length ? html`<div style=${{ marginTop: "12px" }}>
        <div className="hint" style=${{ marginBottom: "6px" }}>OPEN TASKS</div>
        ${tasks.map(function (task) {
          return html`<div className="meta" key=${task.id} style=${{ fontFamily: "var(--mono)", fontSize: "11px", color: "var(--ink-2)", padding: "2px 0" }}>
            [ ] ${task.title}${task.estimate_minutes ? "  ~" + task.estimate_minutes + "m" : ""}
            ${task.blocker ? html`<span className="pill warn" style=${{ marginLeft: "8px" }}>blocked</span>` : null}
          </div>`;
        })}
      </div>` : null}
    </section>`;
  }

  function ReviewPanel(props) {
    var review = props.d.review;
    if (!review) {
      return html`<section className="panel">
        <header><h2>Daily Review <span>// not generated yet</span></h2></header>
        <div className="muted-note">
          focusledger review write   →   focusledger review generate
        </div>
      </section>`;
    }
    var llmOk = review.llm_status === "ok";
    return html`<section className="panel">
      <header>
        <h2>Daily Review <span>// ${review.generator}</span></h2>
        <span className=${"pill " + (llmOk ? "good" : "")}>${llmOk ? "local model" : "deterministic"}</span>
      </header>
      <div className="review-md">${review.markdown}</div>
    </section>`;
  }

  function TableView(props) {
    var d = props.d;
    if (!d.attSegs.length) return null;
    return html`<details className="tableview">
      <summary>Attention segments — table view (${d.attSegs.length})</summary>
      <div className="tv-scroll">
        <table className="tv">
          <thead><tr><th>Start</th><th>End</th><th>State</th><th className="num">Duration</th><th className="num">Weight</th><th className="num">Max idle</th></tr></thead>
          <tbody>
            ${d.attSegs.map(function (s, i) {
              return html`<tr key=${i}>
                <td>${s.start_label}</td><td>${s.end_label}</td>
                <td><${Swatch} color=${STATE_COLOR[s.state]} />${STATE_LABEL[s.state]}</td>
                <td className="num">${fmtDurLong(s.duration_seconds)}</td>
                <td className="num">×${fmtWeight(s.weight)}</td>
                <td className="num">${s.max_idle_seconds == null ? "—" : fmtDurLong(s.max_idle_seconds)}</td>
              </tr>`;
            })}
          </tbody>
        </table>
      </div>
    </details>`;
  }

  // ---------- date navigation ----------
  function DateNav(props) {
    var days = props.days, date = props.date, setDate = props.setDate;
    var dates = days.dates.slice();
    if (dates.indexOf(days.today) < 0) dates.push(days.today);   // today is always selectable: it is live
    var i = dates.indexOf(date);
    var prev = i > 0 ? dates[i - 1] : null;
    var next = i >= 0 && i < dates.length - 1 ? dates[i + 1] : null;
    return html`<div className="date-nav">
      <button type="button" className="btn" disabled=${!prev} title="Previous tracked day"
        onClick=${function () { setDate(prev); }}>‹</button>
      <select className="date-select" value=${date} aria-label="Day"
        onChange=${function (ev) { setDate(ev.target.value); }}>
        ${dates.slice().reverse().map(function (d) {
          return html`<option key=${d} value=${d}>${d === days.today ? d + " · today" : d}</option>`;
        })}
      </select>
      <button type="button" className="btn" disabled=${!next} title="Next tracked day"
        onClick=${function () { setDate(next); }}>›</button>
      ${date !== days.today
        ? html`<button type="button" className="btn" onClick=${function () { setDate(days.today); }}>Today</button>`
        : null}
    </div>`;
  }

  // ---------- storage ----------
  function StoragePanel(props) {
    var s = props.storage;
    var total = s.file_bytes + s.wal_bytes;
    var pages = s.used_bytes + s.free_bytes;
    var span = function (first, last) { return first ? (first === last ? first : first + " → " + last) : "—"; };
    var rows = [
      ["Raw samples", fmtCount(s.raw.rows) + " rows",
       s.raw.days + " day(s) · " + span(s.raw.first_date, s.raw.last_date) + " · kept " + s.raw.retention_days + " days"],
      ["Archived days", s.archived.days + " day(s)",
       span(s.archived.first_date, s.archived.last_date) + " · " + fmtCount(s.archived.activity_segments) +
       " activity + " + fmtCount(s.archived.attention_segments) + " attention segments"],
      ["Heartbeats", fmtCount(s.heartbeats) + " rows", "liveness and missing-data detection"],
      ["Applications", fmtCount(s.applications) + " apps", "lookup table shared by every sample"]
    ];
    var freeShare = pages ? s.free_bytes / pages : 0;
    return html`<section className="panel storage">
      <header>
        <h2>Storage <span>// local SQLite · schema v${s.schema_version}</span></h2>
        <div className="hint" title=${s.path}>${s.path}</div>
      </header>
      <div className="storage-head">
        <div><div className="k">File</div><div className="big">${fmtBytes(total)}</div>
          <div className="foot">${s.wal_bytes ? "incl. " + fmtBytes(s.wal_bytes) + " write-ahead log" : "write-ahead log empty"}</div></div>
        <div><div className="k">In use</div><div className="big">${fmtBytes(s.used_bytes)}</div>
          <div className="foot">pages holding data</div></div>
        <div><div className="k">Free</div><div className="big">${fmtBytes(s.free_bytes)}</div>
          <div className="foot">freed but still in the file</div></div>
      </div>
      <div className="stack" title=${"in use " + fmtBytes(s.used_bytes) + " · free " + fmtBytes(s.free_bytes)}>
        <div style=${{ flex: (1 - freeShare) + " 0 0", background: "var(--accent)", opacity: 0.8 }}></div>
        ${freeShare > 0 ? html`<div style=${{ flex: freeShare + " 0 0", background: "var(--ink-3)", opacity: 0.5 }}></div>` : null}
      </div>
      <div className="storage-rows">
        ${rows.map(function (r) {
          return html`<div className="storage-row" key=${r[0]}>
            <span className="name">${r[0]}</span><span className="val">${r[1]}</span><span className="detail">${r[2]}</span>
          </div>`;
        })}
      </div>
      ${s.raw.pending_archive_days > 0 ? html`<div className="notice">
        ${s.raw.pending_archive_days} raw day(s) are past retention. Archiving turns the samples of each day into a
        few hundred segments and frees most of their space: focusledger db prune</div>` : null}
      ${freeShare > 0.05 ? html`<div className="notice">
        ${fmtBytes(s.free_bytes)} of the file is free space SQLite will reuse. To give it back to the disk now,
        stop the agent and run: focusledger db compact --yes</div>` : null}
      <div className="foot-line">Last archive run: ${s.last_archive_run_at ? s.last_archive_run_at.slice(0, 16).replace("T", " ") + " UTC" : "never"}</div>
    </section>`;
  }

  window.FocusLedgerUI.panels = Object.freeze({
    CategoryPanel, DateNav, DeliverablePanel, RangePanels, ReviewPanel, Sessions, StoragePanel,
    TableView,
  });
})();
