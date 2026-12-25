/* FocusLedger live report UI — React 18 + htm (no build step).
 *
 * Two delivery modes, one codebase:
 *   live   — fetches /api/report and polls, so the page tracks the agent
 *   static — reads an inlined <script id="focusledger-data"> payload (export)
 */
(function () {
  "use strict";

  const { useState, useEffect, useMemo, useRef, useCallback } = React;
  const html = htm.bind(React.createElement);
  const { MIN_SPAN, SESSION_MIN, fmtDur, clamp, fmtBytes, useDerived, LivePill, StatTiles, ChartPanel } = window.FocusLedgerUI.timeline;
  const { Sessions, RangePanels, CategoryPanel, DeliverablePanel, ReviewPanel, TableView, DateNav, StoragePanel } = window.FocusLedgerUI.panels;
  const { postJson } = window.FocusLedgerUI.answers;
  const { AnalystPanel } = window.FocusLedgerUI.conversation;

  // ---------- data ----------
  function readInlineData() {
    var node = document.getElementById("focusledger-data");
    if (!node) return null;
    try { return JSON.parse(node.textContent); } catch (e) { return null; }
  }

  // Tracked dates, today and the date the server was started for. Refreshed
  // now and then so a day the agent starts while the page is open appears.
  function useDays(isStatic) {
    var s = useState(null); var days = s[0], setDays = s[1];
    useEffect(function () {
      if (isStatic) return;
      var alive = true, timer = null;
      function load() {
        fetch("/api/days", { cache: "no-store" })
          .then(function (r) { if (!r.ok) throw new Error("HTTP " + r.status); return r.json(); })
          .then(function (payload) { if (alive) setDays(payload); })
          .catch(function () {})
          .finally(function () { if (alive) timer = setTimeout(load, 60000); });
      }
      load();
      return function () { alive = false; if (timer) clearTimeout(timer); };
    }, [isStatic]);
    return days;
  }

  // Database size and what fills it. Counting rows is cheap but not free, so
  // this refreshes once a minute rather than with every report poll.
  function useStorage(isStatic, refreshKey) {
    var s = useState(null); var storage = s[0], setStorage = s[1];
    useEffect(function () {
      if (isStatic) return;
      var alive = true, timer = null;
      function load() {
        fetch("/api/storage", { cache: "no-store" })
          .then(function (r) { if (!r.ok) throw new Error("HTTP " + r.status); return r.json(); })
          .then(function (payload) { if (alive) setStorage(payload); })
          .catch(function () {})
          .finally(function () { if (alive) timer = setTimeout(load, 60000); });
      }
      load();
      return function () { alive = false; if (timer) clearTimeout(timer); };
    }, [isStatic, refreshKey]);
    return storage;
  }

  // The report for one day. Only today is live: it is polled at the pace of
  // the agent, while a past day is fetched once. The data of the previous day
  // stays on screen until the next arrives, so switching does not blank the page.
  function useReport(date, today, refreshKey) {
    var inline = useMemo(readInlineData, []);
    var isStatic = !!inline;
    var state = useState(inline);
    var data = state[0], setData = state[1];
    var errState = useState(null); var error = errState[0], setError = errState[1];
    var stampState = useState(inline ? Date.now() : null);
    var updatedAt = stampState[0], setUpdatedAt = stampState[1];
    var loadingState = useState(false); var loading = loadingState[0], setLoading = loadingState[1];

    useEffect(function () {
      if (isStatic || !date) return;
      var alive = true;
      var timer = null;
      var nextDelay = 5000;
      var live = date === today;
      setLoading(true);
      function tick() {
        fetch("/api/report?date=" + (live ? "today" : date), { cache: "no-store" })
          .then(function (r) { if (!r.ok) throw new Error("HTTP " + r.status); return r.json(); })
          .then(function (payload) {
            if (!alive) return;
            setData(payload); setError(null); setUpdatedAt(Date.now()); setLoading(false);
            var agent = payload && payload.agent;
            nextDelay = Math.max(2000, ((agent && agent.poll_interval_seconds) || 5) * 1000);
          })
          .catch(function (e) { if (alive) { setError(String(e.message || e)); setLoading(false); } })
          .finally(function () {
            if (!alive || !live) return;
            timer = setTimeout(tick, nextDelay);
          });
      }
      tick();
      return function () { alive = false; if (timer) clearTimeout(timer); };
      // eslint-disable-next-line
    }, [isStatic, date, today, refreshKey]);

    return { data: data, error: error, updatedAt: updatedAt, isStatic: isStatic, loading: loading };
  }

  // ---------- app ----------
  function BriefPanel() {
    var [brief, setBrief] = useState(null);
    var [status, setStatus] = useState("");
    var [busy, setBusy] = useState(false);
    async function refresh() {
      setBusy(true);
      setStatus("");
      try {
        var response = await fetch("/api/brief", { cache: "no-store" });
        var result = await response.json();
        if (!response.ok) throw new Error(result.error || "Could not load the brief.");
        setBrief(result);
      } catch (err) {
        setBrief(null);
        setStatus(err.message);
      } finally {
        setBusy(false);
      }
    }
    async function copy() {
      try {
        await navigator.clipboard.writeText(brief.text);
        setStatus("Copied.");
      } catch (err) {
        setStatus("Clipboard unavailable. Select and copy the displayed brief.");
      }
    }
    return html`<section className="panel">
      <header><h2>Current activity brief ${brief ? html`<span>${brief.privacy}</span>` : null}</h2>
        <button className="btn" onClick=${refresh} disabled=${busy}>${brief ? "Refresh" : "Show brief"}</button>
        ${brief ? html`<button className="btn" onClick=${copy} disabled=${busy}>Copy</button>` : null}
      </header>
      ${brief ? html`<pre className="brief-text">${brief.text}</pre>` : null}
      ${status ? html`<div role="status">${status}</div>` : null}
    </section>`;
  }

  function App(props) {
    var isStatic = useMemo(function () { return !!readInlineData(); }, []);
    var days = useDays(isStatic);
    // Bumped when an approved change rewrites how the data reads.
    var refreshState = useState(0); var refreshKey = refreshState[0], setRefreshKey = refreshState[1];
    var onDataChanged = useCallback(function () { setRefreshKey(function (k) { return k + 1; }); }, []);
    var storage = useStorage(isStatic || props.analyst, refreshKey);
    var storageOpen = useState(false); var showStorage = storageOpen[0], setShowStorage = storageOpen[1];
    var dateState = useState(null); var date = dateState[0], setDate = dateState[1];
    useEffect(function () {
      if (days && !date) {
        var requested = location.hash.slice("#activity/".length);
        setDate(days.dates.includes(requested) ? requested : days.initial);
      }
    }, [days, date]);
    var rep = useReport(props.analyst ? null : date, days && days.today, refreshKey);
    var data = rep.data;
    var d = useDerived(data);
    var viewState = useState(null); var view = viewState[0], setView = viewState[1];
    var isoState = useState(null); var isolated = isoState[0], setIsolated = isoState[1];
    var hoverState = useState(null); var hoverApp = hoverState[0], setHoverApp = hoverState[1];
    var followRef = useRef(true);
    var viewDateRef = useRef(null);

    // Keep zoom across live refreshes; follow the right edge if we were pinned
    // there. A different day starts again from its whole span.
    var domain = d && d.domain;
    var dataDate = data && data.meta && data.meta.date;
    useEffect(function () {
      if (!domain) return;
      var fresh = viewDateRef.current !== dataDate;
      viewDateRef.current = dataDate;
      if (fresh) followRef.current = true;
      setView(function (prev) {
        if (!prev || fresh) return { start: domain.start, end: domain.end };
        var sp = Math.min(prev.end - prev.start, domain.end - domain.start);
        if (followRef.current) return { start: Math.max(domain.start, domain.end - sp), end: domain.end };
        var s = clamp(prev.start, domain.start, domain.end - sp);
        return { start: s, end: s + sp };
      });
    }, [domain && domain.start, domain && domain.end, dataDate]);

    var openDate = useCallback(function (day) {
      if (location.hash === "#analyst") { location.hash = "activity/" + day; return; }
      setDate(day);
      window.scrollTo({ top: 0, behavior: "smooth" });
    }, []);

    var setViewTracked = useCallback(function (v) {
      setView(function (prev) {
        var next = typeof v === "function" ? v(prev) : v;
        if (domain) followRef.current = (domain.end - next.end) < 1.5;
        return next;
      });
    }, [domain]);

    useEffect(function () {
      function onKey(ev) {
        if (!view || !domain) return;
        if (ev.target && /^(input|textarea|select)$/i.test(ev.target.tagName || "")) return;
        var sp = view.end - view.start;
        if (ev.key === "ArrowLeft" || ev.key === "ArrowRight") {
          var delta = sp * 0.2 * (ev.key === "ArrowLeft" ? -1 : 1);
          setViewTracked({ start: clamp(view.start + delta, domain.start, domain.end - sp), end: clamp(view.start + delta, domain.start, domain.end - sp) + sp });
          ev.preventDefault();
        } else if (ev.key === "+" || ev.key === "=" || ev.key === "-" || ev.key === "_") {
          var f = (ev.key === "+" || ev.key === "=") ? 0.6 : 1 / 0.6;
          var c = (view.start + view.end) / 2;
          var ns = clamp(sp * f, MIN_SPAN, domain.end - domain.start);
          var s = clamp(c - ns / 2, domain.start, domain.end - ns);
          setViewTracked({ start: s, end: s + ns });
          ev.preventDefault();
        } else if (ev.key === "0" || ev.key === "Escape") {
          setViewTracked({ start: domain.start, end: domain.end });
        }
      }
      window.addEventListener("keydown", onKey);
      return function () { window.removeEventListener("keydown", onKey); };
    }, [view, domain, setViewTracked]);

    if (props.analyst && !isStatic) {
      return html`<div className="console"><${AnalystPanel} screenAllowed=${props.screenAllowed} draft=${props.draft} onDraft=${props.onDraft} onDate=${openDate} dates=${(days && days.dates) || []}
        refreshKey=${refreshKey} onChanged=${onDataChanged} /></div>`;
    }
    if (!data) {
      return html`<div className="console"><div className="empty">${rep.error ? "CONNECTION LOST — " + rep.error : "LOADING…"}</div></div>`;
    }

    var meta = data.meta || {};
    var agent = data.agent;
    var live = !rep.isStatic && meta.live !== false;
    var lastTracked = days && days.dates.length ? days.dates[days.dates.length - 1] : null;
    var switching = rep.loading;

    return html`<div className="console">
      <div className="masthead">
        <div className="brand">
          <div className="mark">FOCUS<b>LEDGER</b></div>
          <div className="sub">Attention Ledger</div>
          <${LivePill} agent=${agent} isStatic=${rep.isStatic} />
        </div>
        <div className="meta-grid">
          <div><div className="k">Date</div><div className="v">${days && date
            ? html`<${DateNav} days=${days} date=${date} setDate=${setDate} />` : meta.date}</div></div>
          <div><div className="k">Tracked</div><div className="v">${fmtDur(data.attention.raw_seconds)}</div></div>
          ${storage ? html`<div><div className="k">Database</div><div className="v">
            <button type="button" className=${"size-btn" + (showStorage ? " on" : "")}
              title="Show what the database holds" aria-expanded=${showStorage}
              onClick=${function () { setShowStorage(!showStorage); }}>${fmtBytes(storage.file_bytes + storage.wal_bytes)}</button>
          </div></div>` : null}
          <div><div className="k">Updated</div><div className="v">${rep.updatedAt ? new Date(rep.updatedAt).toLocaleTimeString() : "—"}</div></div>
        </div>
      </div>
      ${showStorage && storage ? html`<${StoragePanel} storage=${storage} />` : null}

      ${rep.error ? html`<div className="error-banner">Lost contact with the FocusLedger server (${rep.error}). Showing the last data received; retrying…</div>` : null}
      ${agent && agent.pending_archive_days > 0 && !showStorage ? html`<div className="notice">
        ${agent.pending_archive_days} day(s) of raw samples are past retention and not archived yet.
        The agent archives them when it starts, or run: focusledger db prune</div>` : null}

      ${!rep.isStatic ? html`<${BriefPanel} />` : null}
      ${!rep.isStatic ? html`<${AnalystPanel} onDate=${openDate} dates=${(days && days.dates) || []}
        refreshKey=${refreshKey} onChanged=${onDataChanged} />` : null}

      <div className=${switching ? "day is-loading" : "day"}>
      ${!d.hasData
        ? html`<div className="empty">
            NO SAMPLES FOR THIS DAY${live ? " YET" : ""}
            ${lastTracked && lastTracked !== meta.date ? html`<div style=${{ marginTop: "14px" }}>
              <button type="button" className="btn on" onClick=${function () { setDate(lastTracked); }}>
                Open the last tracked day · ${lastTracked}</button></div>` : null}
          </div>`
        : html`<div>
            <${StatTiles} data=${data} derived=${d} />
            ${view ? html`<${ChartPanel} data=${data} derived=${d} view=${view} setView=${setViewTracked}
              isolated=${isolated} setIsolated=${setIsolated} hoverApp=${hoverApp} live=${live} />` : null}
            <section className="panel">
              <header>
                <h2>Deep Work Sessions <span>// ≥${SESSION_MIN} min sustained · whole day</span></h2>
                <div className="hint">click a session to zoom to it</div>
              </header>
              <${Sessions} d=${d} onGo=${function (s) { setViewTracked({ start: s.start - 5, end: s.end + 5 }); }} />
            </section>
            ${view ? html`<${CategoryPanel} d=${d} view=${view} />` : null}
            <${DeliverablePanel} d=${d} />
            ${view ? html`<${RangePanels} d=${d} view=${view} setHoverApp=${setHoverApp} />` : null}
            <${ReviewPanel} d=${d} />
            <${TableView} d=${d} />
          </div>`}
      </div>

      <div className="foot-note">
        Derived at request time from raw samples · poll ${meta.poll_interval_seconds}s
        ${live ? " · live" : " · snapshot"}
      </div>
    </div>`;
  }

  var root = ReactDOM.createRoot(document.getElementById("root"));
  if (window.FocusLedgerWorkspace && !document.getElementById("focusledger-data")) {
    root.render(React.createElement(window.FocusLedgerWorkspace, {Activity:App, postJson:postJson}));
  } else {
    root.render(html`<${App} />`);
  }
})();
