/* FocusLedger: Timeline geometry, formatting and chart interactions. */
(function () {
  "use strict";

  const { useState, useEffect, useMemo, useRef, useCallback, useLayoutEffect } = React;
  const html = htm.bind(React.createElement);
  window.FocusLedgerUI = {};

  // ---------- constants ----------
  var STATE_ORDER = ["active", "low_activity", "attention_gap", "interrupted", "hard_idle", "unknown"];
  var STATE_LABEL = {
    active: "Active", low_activity: "Low activity", attention_gap: "Attention gap",
    interrupted: "Interrupted", hard_idle: "Hard idle", unknown: "Unknown"
  };
  var cssVar = function (n) { return getComputedStyle(document.documentElement).getPropertyValue(n).trim(); };
  var STATE_COLOR = {};
  STATE_ORDER.forEach(function (s) { STATE_COLOR[s] = cssVar("--st-" + s); });
  var ACCENT = cssVar("--accent"), INK3 = cssVar("--ink-3"), SURFACE = cssVar("--surface");
  var GRID = cssVar("--grid"), GRID_STRONG = cssVar("--grid-strong");
  var MONO = cssVar("--mono");
  var APP_PALETTE = ["#9085e9", "#d55181", "#3987e5", "#c98500", "#199e70", "#d95926"];
  var APP_OTHER = "#5a6d88";

  // Category colours: one hue family per meaning — green/blue = output,
  // warm = leaking time, grey = unknown. Kept distinct from the attention
  // state colours by living on their own row with their own legend.
  var CATEGORY_COLOR = {
    productive_core: "#22c39a",
    learning_general: "#3987e5",
    neutral_educational: "#9085e9",
    admin: "#5f7a99",
    communication: "#199e70",
    social: "#d55181",
    entertainment: "#fab219",
    gaming: "#d95926",
    idle: "#3d4c60",
    attention_gap: "#8a6a2f",
    unknown: "#5a6d88"
  };
  var CAT = { h: 26, top: 3, bottom: 3 };

  var MIN_SPAN = 2;            // minutes — how deep zoom can go
  var SESSION_MIN = 25, SLACK_MIN = 5;
  var BUCKET = 15;             // focus-density bucket, minutes
  var PAD = { left: 6, right: 6 };
  var SKY = { top: 12, bottom: 8, h: 168 };
  var DEN = { top: 4, bottom: 4, h: 48 };
  var LANE_H = 20, LANE_GAP = 4, APP_TOP = 8, APP_BOTTOM = 24;
  var MM = { h: 46, top: 4, bottom: 8 };
  var FLOOR = 7;

  // ---------- helpers ----------
  function pad2(n) { return (n < 10 ? "0" : "") + n; }
  function fmtDur(sec) {
    sec = Math.round(sec || 0);
    var h = Math.floor(sec / 3600), m = Math.floor((sec % 3600) / 60), s = sec % 60;
    if (h) return h + "h " + pad2(m) + "m";
    if (m) return m + "m " + pad2(s) + "s";
    return s + "s";
  }
  function fmtDurLong(sec) {
    sec = Math.round(sec || 0);
    var h = Math.floor(sec / 3600), m = Math.floor((sec % 3600) / 60), s = sec % 60;
    if (h) return h + "h " + pad2(m) + "m " + pad2(s) + "s";
    if (m) return m + "m " + pad2(s) + "s";
    return s + "s";
  }
  function splitDur(sec) {
    sec = Math.round(sec || 0);
    var h = Math.floor(sec / 3600), m = Math.floor((sec % 3600) / 60), s = sec % 60;
    if (h) return [h + "h " + pad2(m), "m"];
    if (m) return [m + "m " + pad2(s), "s"];
    return [String(s), "s"];
  }
  function clock(min) { var t = Math.max(0, min); return pad2(Math.floor(t / 60) % 24) + ":" + pad2(Math.floor(t % 60)); }
  function clockS(min) {
    var t = Math.max(0, min);
    return pad2(Math.floor(t / 60) % 24) + ":" + pad2(Math.floor(t % 60)) + ":" + pad2(Math.floor((t * 60) % 60));
  }
  function clamp(v, lo, hi) { return v < lo ? lo : v > hi ? hi : v; }
  function overlap(a0, a1, b0, b1) { return Math.max(0, Math.min(a1, b1) - Math.max(a0, b0)); }
  function fmtWeight(w) { w = (w == null ? 0 : w); return (w % 1 === 0) ? w.toFixed(1) : String(w); }
  function fmtBytes(n) {
    n = n || 0;
    if (n >= 1e9) return (n / 1e9).toFixed(2) + " GB";
    if (n >= 1e6) return (n / 1e6).toFixed(1) + " MB";
    if (n >= 1e3) return (n / 1e3).toFixed(0) + " KB";
    return n + " B";
  }
  function fmtCount(n) { return (n || 0).toLocaleString("en-US"); }
  function nowMinutes() { var d = new Date(); return d.getHours() * 60 + d.getMinutes() + d.getSeconds() / 60; }

  // ---------- derived analytics ----------
  function useDerived(data) {
    return useMemo(function () {
      if (!data) return null;
      var att = data.attention || {};
      var attSegs = (att.segments || []).slice().sort(function (a, b) { return a.start_min - b.start_min; });
      var actSegs = ((data.activity && data.activity.segments) || []).slice().sort(function (a, b) { return a.start_min - b.start_min; });

      // app lanes, ordered by whole-day time
      var appRank = ((data.activity && data.activity.apps) || []).map(function (a) { return a.process; });
      var laneNames = appRank.slice(0, APP_PALETTE.length);
      var hasOther = appRank.length > laneNames.length;
      if (hasOther) laneNames = laneNames.concat(["Other"]);
      if (!laneNames.length) laneNames = ["—"];
      var colorMap = {};
      appRank.forEach(function (p, i) { if (i < APP_PALETTE.length) colorMap[p] = APP_PALETTE[i]; });

      // collapse consecutive same-process runs (title change is not a switch)
      var procRuns = [];
      actSegs.forEach(function (s) {
        var last = procRuns[procRuns.length - 1];
        if (last && last.process === s.process && s.start_min - last.end_min <= 1) last.end_min = s.end_min;
        else procRuns.push({ process: s.process, start_min: s.start_min, end_min: s.end_min });
      });

      // deep-work sessions: sustained weight >= 0.5, tolerating short dips
      var sessions = [], cur = null;
      function flush() { if (cur && cur.end - cur.start >= SESSION_MIN) sessions.push(cur); cur = null; }
      attSegs.forEach(function (s) {
        var dur = s.end_min - s.start_min;
        // Missing samples cannot supply continuity between two focus sessions.
        if (cur && s.start_min - cur.end > SLACK_MIN) flush();
        if (s.weight >= 0.5) {
          if (!cur) cur = { start: s.start_min, end: s.end_min, eff: dur * 60 * s.weight, slack: 0 };
          else { cur.end = s.end_min; cur.eff += dur * 60 * s.weight; cur.slack = 0; }
        } else if (cur) {
          cur.slack += dur;
          if (cur.slack > SLACK_MIN) flush();
        }
      });
      flush();

      var lo = Infinity, hi = -Infinity;
      attSegs.concat(actSegs).forEach(function (s) { lo = Math.min(lo, s.start_min); hi = Math.max(hi, s.end_min); });
      var domain = null;
      if (isFinite(lo)) {
        domain = { start: Math.floor(lo / 60) * 60, end: Math.ceil(hi / 60) * 60 };
        if (domain.end - domain.start < 60) domain.end = domain.start + 60;
      }

      var catSegs = ((data.categories && data.categories.segments) || [])
        .slice().sort(function (a, b) { return a.start_min - b.start_min; });

      var trackedHours = (att.raw_seconds || 0) / 3600;
      return {
        catSegs: catSegs,
        categoryTotals: (data.categories && data.categories.totals) || {},
        categoryLabels: (data.categories && data.categories.labels) || {},
        workday: data.workday || null,
        distractions: data.distractions || [],
        deliverables: data.deliverables || { attributed: [], stalled: [], open_tasks: [] },
        review: data.review || null,
        attSegs: attSegs, actSegs: actSegs, laneNames: laneNames, hasOther: hasOther,
        colorMap: colorMap, procRuns: procRuns, sessions: sessions, domain: domain,
        switches: Math.max(0, procRuns.length - 1),
        switchRate: trackedHours > 0 ? Math.max(0, procRuns.length - 1) / trackedHours : 0,
        deepWorkSec: sessions.reduce(function (a, s) { return a + (s.end - s.start) * 60; }, 0),
        hasData: attSegs.length > 0 || actSegs.length > 0
      };
    }, [data]);
  }

  function laneIndexOf(d, proc) {
    var i = d.laneNames.indexOf(proc);
    if (i >= 0 && (!d.hasOther || i < d.laneNames.length - 1)) return i;
    return d.hasOther ? d.laneNames.length - 1 : 0;
  }
  function appColorOf(d, p) { return d.colorMap[p] || APP_OTHER; }

  // ---------- width measurement ----------
  function useWidth(ref) {
    var s = useState(900); var width = s[0], setWidth = s[1];
    useLayoutEffect(function () {
      if (!ref.current) return;
      function measure() { if (ref.current) setWidth(ref.current.clientWidth || 900); }
      measure();
      var ro = (typeof ResizeObserver !== "undefined") ? new ResizeObserver(measure) : null;
      if (ro && ref.current) ro.observe(ref.current);
      window.addEventListener("resize", measure);
      return function () { if (ro) ro.disconnect(); window.removeEventListener("resize", measure); };
    }, [ref]);
    return width;
  }

  // ---------- small presentational pieces ----------
  function Swatch(props) { return html`<span className="swatch" style=${{ background: props.color }}></span>`; }

  function LivePill(props) {
    var agent = props.agent, isStatic = props.isStatic;
    if (isStatic) return html`<span className="live-pill"><span className="dot"></span>Snapshot</span>`;
    if (!agent || agent.status === "unknown") return html`<span className="live-pill"><span className="dot"></span>No agent</span>`;
    if (agent.status === "paused" && !agent.stale) return html`<span className="live-pill"><span className="dot"></span>Paused</span>`;
    if (agent.status === "stopped") return html`<span className="live-pill"><span className="dot"></span>Stopped</span>`;
    var stale = agent.stale;
    return html`<span className=${"live-pill " + (stale ? "stale" : "on")}>
      <span className="dot"></span>${stale ? "Agent stale" : "Live"}
    </span>`;
  }

  function StatTiles(props) {
    var data = props.data, d = props.derived;
    var att = data.attention || {};
    var raw = att.raw_seconds || 0, eff = att.effective_seconds || 0;
    var ratio = raw > 0 ? eff / raw : 0;
    var apps = (data.activity && data.activity.apps) || [];
    var top = apps.length ? apps[0] : null;
    var longest = d.sessions.length ? Math.max.apply(null, d.sessions.map(function (s) { return (s.end - s.start) * 60; })) : 0;
    var tiles = [
      { label: "Effective focus", v: splitDur(eff), accent: true, foot: "weighted attention time" },
      { label: "Tracked", v: splitDur(raw), foot: "raw sampled time" },
      { label: "Focus ratio", v: [Math.round(ratio * 100), "%"], meter: ratio, foot: fmtDur(att.totals ? att.totals.active : 0) + " fully active" },
      { label: "Deep work", v: splitDur(d.deepWorkSec), foot: d.sessions.length + " session" + (d.sessions.length === 1 ? "" : "s") + (longest ? " · best " + fmtDur(longest) : "") },
      { label: "App switches", v: [String(d.switches), "x"], foot: d.switchRate ? d.switchRate.toFixed(1) + " per hour" : "—" },
      { label: "Top app", text: top ? top.process : "—", foot: top ? fmtDur(top.total_seconds) : "no activity" }
    ];
    return html`<div className="stats">
      ${tiles.map(function (t, i) {
        return html`<div className=${"tile" + (t.accent ? " accent" : "")} key=${i}>
          <div className="label">${t.label}</div>
          ${t.text != null
            ? html`<div className="value small">${t.text}</div>`
            : html`<div className="value">${t.v[0]}<small> ${t.v[1]}</small></div>`}
          ${t.meter != null ? html`<div className="meter"><i style=${{ width: Math.round(t.meter * 100) + "%" }}></i></div>` : null}
          <div className="foot">${t.foot}</div>
        </div>`;
      })}
    </div>`;
  }

  // ---------- chart panel ----------
  function ChartPanel(props) {
    var data = props.data, d = props.derived;
    var view = props.view, setView = props.setView;
    var isolated = props.isolated, setIsolated = props.setIsolated;
    var hoverApp = props.hoverApp;
    var live = props.live;

    var stackRef = useRef(null);
    var width = useWidth(stackRef);
    var cursorState = useState(null); var cursor = cursorState[0], setCursor = cursorState[1];
    var selState = useState(null); var sel = selState[0], setSel = selState[1];
    var dragRef = useRef(null);
    var panState = useState(false); var panning = panState[0], setPanning = panState[1];

    var span = view.end - view.start;
    var plotW = Math.max(10, width - PAD.left - PAD.right);
    var xOf = useCallback(function (min) { return PAD.left + (min - view.start) / (view.end - view.start) * plotW; }, [view, plotW]);
    var minAt = useCallback(function (px) { return view.start + (px - PAD.left) / plotW * (view.end - view.start); }, [view, plotW]);

    var domain = d.domain;
    var clampView = useCallback(function (v) {
      var sp = clamp(v.end - v.start, MIN_SPAN, domain.end - domain.start);
      var mid = (v.start + v.end) / 2;
      var s = mid - sp / 2, e = mid + sp / 2;
      if (s < domain.start) { e += domain.start - s; s = domain.start; }
      if (e > domain.end) { s -= e - domain.end; e = domain.end; }
      return { start: Math.max(domain.start, s), end: Math.min(domain.end, e) };
    }, [domain]);

    // wheel must be a non-passive native listener to preventDefault
    useEffect(function () {
      var node = stackRef.current;
      if (!node) return;
      function onWheel(ev) {
        ev.preventDefault();
        var rect = node.getBoundingClientRect();
        var px = ev.clientX - rect.left;
        var anchor = clamp(minAt(px), view.start, view.end);
        var factor = Math.exp(ev.deltaY * (ev.ctrlKey ? 0.012 : 0.0026));
        var newSpan = clamp((view.end - view.start) * factor, MIN_SPAN, domain.end - domain.start);
        var frac = (anchor - view.start) / (view.end - view.start);
        setView(clampView({ start: anchor - frac * newSpan, end: anchor - frac * newSpan + newSpan }));
      }
      node.addEventListener("wheel", onWheel, { passive: false });
      return function () { node.removeEventListener("wheel", onWheel); };
    }, [minAt, view, domain, clampView, setView]);

    function relX(ev) {
      var rect = stackRef.current.getBoundingClientRect();
      return ev.clientX - rect.left;
    }
    function onPointerDown(ev) {
      var px = relX(ev);
      stackRef.current.setPointerCapture(ev.pointerId);
      if (ev.shiftKey) { dragRef.current = { mode: "sel", anchor: px }; setSel({ x0: px, x1: px }); }
      else { dragRef.current = { mode: "pan", startX: ev.clientX, view: { start: view.start, end: view.end } }; setPanning(true); }
    }
    function onPointerMove(ev) {
      var px = relX(ev);
      var rect = stackRef.current.getBoundingClientRect();
      var drag = dragRef.current;
      if (drag && drag.mode === "pan") {
        var dMin = -(ev.clientX - drag.startX) / plotW * (drag.view.end - drag.view.start);
        setView(clampView({ start: drag.view.start + dMin, end: drag.view.end + dMin }));
        return;
      }
      if (drag && drag.mode === "sel") { setSel({ x0: Math.min(drag.anchor, px), x1: Math.max(drag.anchor, px) }); return; }
      setCursor({ min: clamp(minAt(px), view.start, view.end), x: px, y: ev.clientY - rect.top });
    }
    function onPointerUp(ev) {
      var drag = dragRef.current;
      if (drag && drag.mode === "sel" && sel && sel.x1 - sel.x0 > 6) {
        setView(clampView({ start: minAt(sel.x0), end: minAt(sel.x1) }));
      }
      dragRef.current = null; setSel(null); setPanning(false);
      try { stackRef.current.releasePointerCapture(ev.pointerId); } catch (e) {}
    }
    function onPointerLeave() { if (!dragRef.current) setCursor(null); }

    // ---- segment geometry (memoised: cursor moves must not rebuild these) ----
    var skyBase = SKY.h - SKY.bottom;
    var skyRects = useMemo(function () {
      var out = [];
      d.attSegs.forEach(function (s, i) {
        if (s.end_min <= view.start || s.start_min >= view.end) return;
        var a = Math.max(s.start_min, view.start), b = Math.min(s.end_min, view.end);
        var x0 = xOf(a), x1 = xOf(b);
        var h = FLOOR + s.weight * (skyBase - SKY.top - FLOOR);
        out.push({ i: i, x: x0 + 0.7, y: skyBase - h, w: Math.max(0.8, x1 - x0 - 1.4), h: h, state: s.state });
      });
      return out;
    }, [d.attSegs, view, xOf, skyBase]);

    var laneRects = useMemo(function () {
      var out = [];
      d.actSegs.forEach(function (s, i) {
        if (s.end_min <= view.start || s.start_min >= view.end) return;
        var a = Math.max(s.start_min, view.start), b = Math.min(s.end_min, view.end);
        var x0 = xOf(a), x1 = xOf(b);
        var y = APP_TOP + laneIndexOf(d, s.process) * (LANE_H + LANE_GAP);
        out.push({ i: i, x: x0 + 0.5, y: y + 1, w: Math.max(0.8, x1 - x0 - 1), proc: s.process });
      });
      return out;
    }, [d, view, xOf]);

    var densityBars = useMemo(function () {
      var out = [];
      var base = DEN.h - DEN.bottom;
      var first = Math.floor(view.start / BUCKET) * BUCKET;
      for (var t = first; t < view.end; t += BUCKET) {
        var b0 = Math.max(t, domain.start), b1 = Math.min(t + BUCKET, domain.end);
        if (b1 <= b0) continue;
        var eff = 0;
        d.attSegs.forEach(function (at) {
          if (at.weight <= 0) return;
          var o = overlap(b0, b1, at.start_min, at.end_min);
          if (o > 0) eff += o * 60 * at.weight;
        });
        var cap = (b1 - b0) * 60;
        var ratio = cap > 0 ? Math.min(1, eff / cap) : 0;
        if (ratio <= 0.005) continue;
        var x0 = xOf(Math.max(b0, view.start)), x1 = xOf(Math.min(b1, view.end));
        var h = Math.max(1, (base - DEN.top) * ratio);
        out.push({ x: x0 + 0.7, y: base - h, w: Math.max(0.8, x1 - x0 - 1.4), h: h, key: t });
      }
      return out;
    }, [d.attSegs, view, xOf, domain]);

    var catRects = useMemo(function () {
      var out = [];
      (d.catSegs || []).forEach(function (s, i) {
        if (s.end_min <= view.start || s.start_min >= view.end) return;
        var a = Math.max(s.start_min, view.start), b = Math.min(s.end_min, view.end);
        var x0 = xOf(a), x1 = xOf(b);
        out.push({ key: i, x: x0 + 0.5, w: Math.max(0.8, x1 - x0 - 1), category: s.category });
      });
      return out;
    }, [d.catSegs, view, xOf]);

    var overlays = useMemo(function () {
      var missing = [], marks = [], lines = [];
      var wd = d.workday;
      if (wd) {
        if (wd.start_min != null && wd.start_min >= view.start && wd.start_min <= view.end) {
          lines.push({ key: "ws", x: xOf(wd.start_min), kind: "start", label: "workday" });
        }
        if (wd.end_min != null && wd.end_min >= view.start && wd.end_min <= view.end) {
          lines.push({ key: "we", x: xOf(wd.end_min), kind: "end", label: "offwork" });
        }
        (wd.missing_intervals || []).forEach(function (m, i) {
          if (m.end_min <= view.start || m.start_min >= view.end) return;
          var a = Math.max(m.start_min, view.start), b = Math.min(m.end_min, view.end);
          missing.push({ key: i, x: xOf(a), w: Math.max(2, xOf(b) - xOf(a)),
                         title: "No agent data — " + fmtDur(m.duration_seconds) });
        });
      }
      (d.distractions || []).forEach(function (ev, i) {
        if (ev.at_min < view.start || ev.at_min > view.end) return;
        marks.push({ key: i, x: xOf(ev.at_min),
                     title: ev.kind + " " + fmtDur(ev.duration_seconds) +
                            (ev.reason ? " — " + ev.reason : " — unlabeled") });
      });
      return { missing: missing, marks: marks, lines: lines };
    }, [d.workday, d.distractions, view, xOf]);

    var ticks = useMemo(function () {
      var sp = view.end - view.start;
      var step = sp <= 12 ? 2 : sp <= 45 ? 5 : sp <= 120 ? 15 : sp <= 300 ? 30 : sp <= 600 ? 60 : 120;
      var out = [];
      for (var t = Math.ceil(view.start / step) * step; t <= view.end + 0.01; t += step) {
        out.push({ t: t, x: xOf(t), major: t % 60 === 0 });
      }
      return out;
    }, [view, xOf]);

    var gaps = useMemo(function () {
      return d.attSegs.filter(function (s) {
        if (s.weight > 0 || s.end_min - s.start_min < 20) return false;
        return !(s.end_min <= view.start || s.start_min >= view.end);
      }).map(function (s) {
        var a = Math.max(s.start_min, view.start), b = Math.min(s.end_min, view.end);
        return { x: (xOf(a) + xOf(b)) / 2, w: xOf(b) - xOf(a), label: "· " + fmtDur(s.duration_seconds) + " " + STATE_LABEL[s.state].toLowerCase() + " ·", key: s.start_min };
      }).filter(function (g) { return g.w > 76; });
    }, [d.attSegs, view, xOf]);

    // ---- cursor lookups ----
    var atCursor = useMemo(function () {
      if (!cursor) return null;
      function find(list) {
        for (var i = 0; i < list.length; i++) if (cursor.min >= list[i].start_min && cursor.min < list[i].end_min) return { seg: list[i], i: i };
        return null;
      }
      return { att: find(d.attSegs), act: find(d.actSegs) };
    }, [cursor, d.attSegs, d.actSegs]);

    var laneCount = d.laneNames.length;
    var appH = APP_TOP + laneCount * (LANE_H + LANE_GAP) - LANE_GAP + APP_BOTTOM;
    var nowX = (live && domain) ? xOf(nowMinutes()) : null;
    var showNow = nowX != null && nowMinutes() >= view.start && nowMinutes() <= view.end;

    function segClass(state, isHot) {
      var c = "seg";
      if (isolated && state !== isolated) c += " dim";
      if (isHot) c += " hot";
      return c;
    }

    var presets = [["15m", 15], ["1h", 60], ["3h", 180], ["Day", null]];

    return html`<section className="panel">
      <header>
        <h2>Focus Skyline <span>// attention · density · app lanes</span></h2>
        <div className="controls">
          <span className="zoom-span">${clock(view.start)}–${clock(view.end)} · ${fmtDur(span * 60)}</span>
          ${presets.map(function (p) {
            return html`<button key=${p[0]} type="button" className="btn" onClick=${function () {
              if (p[1] == null) { setView({ start: domain.start, end: domain.end }); return; }
              var c = live ? Math.min(nowMinutes(), domain.end) : (view.start + view.end) / 2;
              setView(clampView({ start: c - p[1] / 2, end: c + p[1] / 2 }));
            }}>${p[0]}</button>`;
          })}
        </div>
      </header>

      <div className="legend">
        ${STATE_ORDER.filter(function (s) { return (data.attention.totals || {})[s] > 0; }).map(function (s) {
          return html`<button key=${s} type="button" className=${isolated === s ? "on" : ""}
            onClick=${function () { setIsolated(isolated === s ? null : s); }}>
            <${Swatch} color=${STATE_COLOR[s]} />${STATE_LABEL[s]}
            <span className="dur">×${fmtWeight((data.attention.weights || {})[s])} · ${fmtDur(data.attention.totals[s])}</span>
          </button>`;
        })}
      </div>

      <div className="readout">
        <div className="ro-item"><span className="ro-k">Time</span><span className="ro-v">${cursor ? clockS(cursor.min) : html`<span className="txt muted">—</span>`}</span></div>
        <div className="ro-item"><span className="ro-k">State</span><span className="ro-v">
          ${atCursor && atCursor.att
            ? html`<${Swatch} color=${STATE_COLOR[atCursor.att.seg.state]} /><span className="txt">${STATE_LABEL[atCursor.att.seg.state]} ×${fmtWeight(atCursor.att.seg.weight)}</span>`
            : html`<span className="txt muted">hover the timeline</span>`}
        </span></div>
        <div className="ro-item grow"><span className="ro-k">App</span><span className="ro-v">
          ${atCursor && atCursor.act
            ? html`<${Swatch} color=${appColorOf(d, atCursor.act.seg.process)} /><span className="txt">${atCursor.act.seg.process}${atCursor.act.seg.title ? "  ·  " + atCursor.act.seg.title : ""}</span>`
            : html`<span className="txt muted">—</span>`}
        </span></div>
      </div>

      <div className="tl-stack" ref=${stackRef}
        onPointerDown=${onPointerDown} onPointerMove=${onPointerMove}
        onPointerUp=${onPointerUp} onPointerCancel=${onPointerUp}
        onPointerLeave=${onPointerLeave}
        onDoubleClick=${function () { setView({ start: domain.start, end: domain.end }); }}>

        <div className=${"stage" + (panning ? " grabbing" : "")}>
          <svg className="tl" viewBox=${"0 0 " + width + " " + SKY.h} height=${SKY.h}>
            ${ticks.map(function (t) { return html`<line key=${t.t} x1=${t.x} x2=${t.x} y1=${SKY.top} y2=${skyBase} stroke=${t.major ? GRID_STRONG : GRID} />`; })}
            ${[1.0, 0.5].map(function (g) {
              var y = skyBase - (FLOOR + g * (skyBase - SKY.top - FLOOR));
              return html`<g key=${g}>
                <line x1=${PAD.left} x2=${width - PAD.right} y1=${y} y2=${y} stroke=${GRID} stroke-dasharray="2 5" />
                <text x=${width - PAD.right} y=${y - 3} fill=${INK3} font-size="8.5" font-family=${MONO} text-anchor="end">×${g.toFixed(1)}</text>
              </g>`;
            })}
            <line x1=${PAD.left} x2=${width - PAD.right} y1=${skyBase} y2=${skyBase} stroke=${GRID_STRONG} />
            ${skyRects.map(function (r) {
              return html`<rect key=${r.i} x=${r.x} y=${r.y} width=${r.w} height=${r.h} rx=${Math.min(3, r.w / 2)}
                fill=${STATE_COLOR[r.state]} opacity="0.92"
                className=${segClass(r.state, atCursor && atCursor.att && atCursor.att.i === r.i)} />`;
            })}
            ${gaps.map(function (g) {
              return html`<text key=${g.key} x=${g.x} y=${skyBase - (skyBase - SKY.top) * 0.5} fill=${INK3}
                font-size="9.5" font-family=${MONO} text-anchor="middle">${g.label}</text>`;
            })}
          </svg>
        </div>

        <div className="stage">
          <svg className="tl" viewBox=${"0 0 " + width + " " + DEN.h} height=${DEN.h}>
            ${ticks.map(function (t) { return html`<line key=${t.t} x1=${t.x} x2=${t.x} y1=${DEN.top} y2=${DEN.h - DEN.bottom} stroke=${t.major ? GRID_STRONG : GRID} />`; })}
            <line x1=${PAD.left} x2=${width - PAD.right} y1=${DEN.h - DEN.bottom} y2=${DEN.h - DEN.bottom} stroke=${GRID} />
            ${densityBars.map(function (b) { return html`<rect key=${b.key} x=${b.x} y=${b.y} width=${b.w} height=${b.h} rx="2" fill=${ACCENT} opacity="0.55" />`; })}
            <rect x=${PAD.left + 2} y=${DEN.top + 1} width="92" height="13" rx="3" fill=${SURFACE} opacity="0.78" />
            <text x=${PAD.left + 7} y=${DEN.top + 10.5} fill=${INK3} font-size="8.5" font-family=${MONO}>FOCUS /${BUCKET}MIN</text>
          </svg>
        </div>

        <div className="stage">
          <svg className="tl" viewBox=${"0 0 " + width + " " + CAT.h} height=${CAT.h}>
            <rect x=${PAD.left} y=${CAT.top} width=${plotW} height=${CAT.h - CAT.top - CAT.bottom}
              rx="3" fill="rgba(255,255,255,0.025)" />
            ${catRects.map(function (r) {
              return html`<rect key=${r.key} x=${r.x} y=${CAT.top} width=${r.w}
                height=${CAT.h - CAT.top - CAT.bottom} rx="2"
                fill=${CATEGORY_COLOR[r.category] || CATEGORY_COLOR.unknown} opacity="0.85" />`;
            })}
            <rect x=${PAD.left + 2} y=${CAT.top + 3} width="62" height="13" rx="3" fill=${SURFACE} opacity="0.8" />
            <text x=${PAD.left + 7} y=${CAT.top + 12.5} fill=${INK3} font-size="8.5" font-family=${MONO}>CATEGORY</text>
          </svg>
        </div>

        <div className="stage">
          <svg className="tl" viewBox=${"0 0 " + width + " " + appH} height=${appH}>
            ${ticks.map(function (t) { return html`<line key=${t.t} x1=${t.x} x2=${t.x} y1=${APP_TOP} y2=${appH - APP_BOTTOM} stroke=${t.major ? GRID_STRONG : GRID} />`; })}
            ${d.laneNames.map(function (n, li) {
              return html`<rect key=${"bg" + li} x=${PAD.left} y=${APP_TOP + li * (LANE_H + LANE_GAP)} width=${plotW} height=${LANE_H} rx="3" fill="rgba(255,255,255,0.025)" />`;
            })}
            ${laneRects.map(function (r) {
              var dim = hoverApp && r.proc !== hoverApp;
              return html`<rect key=${r.i} x=${r.x} y=${r.y} width=${r.w} height=${LANE_H - 2} rx="2.5"
                fill=${appColorOf(d, r.proc)} opacity=${dim ? 0.14 : 0.88}
                className=${(atCursor && atCursor.act && atCursor.act.i === r.i) ? "seg hot" : "seg"} />`;
            })}
            ${d.laneNames.map(function (n, li) {
              var y = APP_TOP + li * (LANE_H + LANE_GAP);
              var text = n.length > 22 ? n.slice(0, 21) + "…" : n;
              return html`<g key=${"lb" + li}>
                <rect x=${PAD.left + 2} y=${y + 2.5} width=${text.length * 5.7 + 20} height=${LANE_H - 5} rx="3" fill=${SURFACE} opacity="0.78" />
                <rect x=${PAD.left + 7} y=${y + LANE_H / 2 - 3.5} width="7" height="7" rx="2" fill=${n === "Other" ? APP_OTHER : appColorOf(d, n)} />
                <text x=${PAD.left + 18} y=${y + LANE_H / 2 + 3.4} fill=${INK3} font-size="9.5" font-family=${MONO}>${text}</text>
              </g>`;
            })}
            ${ticks.map(function (t) {
              return html`<text key=${"lb" + t.t} x=${t.x} y=${appH - 7} fill=${INK3} font-size="10" font-family=${MONO} text-anchor="middle">${clock(t.t)}</text>`;
            })}
          </svg>
        </div>

        ${overlays.missing.map(function (m) {
          return html`<div key=${"m" + m.key} className="overlay-missing" title=${m.title}
            style=${{ left: m.x + "px", width: m.w + "px" }}></div>`;
        })}
        ${overlays.lines.map(function (l) {
          return html`<div key=${l.key} className=${"overlay-workday " + l.kind} style=${{ left: l.x + "px" }}>
            <span className="tag">${l.label}</span></div>`;
        })}
        ${overlays.marks.map(function (m) {
          return html`<div key=${"p" + m.key} className="distraction-pin" title=${m.title}
            style=${{ left: (m.x - 4) + "px", top: "0px" }}></div>`;
        })}
        ${showNow ? html`<div style=${{ position: "absolute", left: nowX + "px", top: 0, bottom: 0, width: "0", borderLeft: "1px dashed " + ACCENT, opacity: 0.75, pointerEvents: "none", zIndex: 4 }}></div>` : null}
        ${cursor ? html`<div style=${{ position: "absolute", left: cursor.x + "px", top: 0, bottom: 0, width: "0", borderLeft: "1px dashed rgba(230,238,247,0.45)", pointerEvents: "none", zIndex: 6 }}></div>` : null}
        ${sel ? html`<div className="selbox" style=${{ left: sel.x0 + "px", width: (sel.x1 - sel.x0) + "px" }}></div>` : null}
        ${cursor && atCursor && (atCursor.att || atCursor.act)
          ? html`<${Tooltip} cursor=${cursor} at=${atCursor} d=${d} width=${width} />` : null}
      </div>

      <div className="minimap-wrap">
        <${Minimap} d=${d} view=${view} setView=${setView} clampView=${clampView} />
      </div>
    </section>`;
  }

  function Tooltip(props) {
    var cursor = props.cursor, at = props.at, d = props.d, width = props.width;
    var ref = useRef(null);
    var posState = useState({ left: cursor.x + 16, top: cursor.y - 12 });
    var pos = posState[0], setPos = posState[1];
    useLayoutEffect(function () {
      var node = ref.current; if (!node) return;
      var tw = node.offsetWidth, th = node.offsetHeight;
      var left = cursor.x + 16; if (left + tw > width) left = cursor.x - tw - 16;
      var top = cursor.y - th - 12; if (top < 0) top = cursor.y + 18;
      setPos({ left: Math.max(0, left), top: Math.max(0, top) });
    }, [cursor.x, cursor.y, width, at]);
    return html`<div className="tooltip" ref=${ref} style=${{ left: pos.left + "px", top: pos.top + "px" }}>
      <div className="tt-time">${clockS(cursor.min)}</div>
      ${at.att ? html`<div>
        <div className="tt-row"><${Swatch} color=${STATE_COLOR[at.att.seg.state]} />
          <span className="nm">${STATE_LABEL[at.att.seg.state]} ×${fmtWeight(at.att.seg.weight)}</span>
          <span className="val">${fmtDur(at.att.seg.duration_seconds)}</span></div>
        <div className="tt-sub">${at.att.seg.start_label.slice(0, 5)}–${at.att.seg.end_label.slice(0, 5)}${at.att.seg.annotation ? " · marked " + at.att.seg.annotation : at.att.seg.max_idle_seconds != null ? " · max idle " + fmtDur(at.att.seg.max_idle_seconds) : ""}</div>
      </div>` : null}
      ${at.act ? html`<div>
        <div className="tt-row"><${Swatch} color=${appColorOf(d, at.act.seg.process)} />
          <span className="nm">${at.act.seg.process}</span>
          <span className="val">${fmtDur(at.act.seg.duration_seconds)}</span></div>
        ${at.act.seg.title ? html`<div className="tt-title">${at.act.seg.title}</div>` : null}
      </div>` : null}
    </div>`;
  }

  function Minimap(props) {
    var d = props.d, view = props.view, setView = props.setView, clampView = props.clampView;
    var ref = useRef(null);
    var width = useWidth(ref);
    var dragRef = useRef(null);
    var dom = d.domain;
    var pw = Math.max(10, width - PAD.left - PAD.right);
    var base = MM.h - MM.bottom;
    function xf(min) { return PAD.left + (min - dom.start) / (dom.end - dom.start) * pw; }
    function minAt(px) { return dom.start + (px - PAD.left) / pw * (dom.end - dom.start); }
    function rel(ev) { return ev.clientX - ref.current.getBoundingClientRect().left; }

    function down(ev) {
      var m = clamp(minAt(rel(ev)), dom.start, dom.end);
      ref.current.setPointerCapture(ev.pointerId);
      if (m >= view.start && m <= view.end && (view.end - view.start) < (dom.end - dom.start)) {
        dragRef.current = { mode: "pan", anchor: m, view: { start: view.start, end: view.end } };
      } else {
        dragRef.current = { mode: "brush", anchor: m };
      }
    }
    function move(ev) {
      var drag = dragRef.current; if (!drag) return;
      var m = clamp(minAt(rel(ev)), dom.start, dom.end);
      if (drag.mode === "pan") {
        var delta = m - drag.anchor;
        setView(clampView({ start: drag.view.start + delta, end: drag.view.end + delta }));
      } else {
        setView(clampView({ start: Math.min(drag.anchor, m), end: Math.max(drag.anchor, m) }));
      }
    }
    function up(ev) { dragRef.current = null; try { ref.current.releasePointerCapture(ev.pointerId); } catch (e) {} }

    var bars = useMemo(function () {
      return d.attSegs.map(function (s, i) {
        var x0 = xf(s.start_min), x1 = xf(s.end_min);
        var h = 3 + s.weight * (base - MM.top - 3);
        return { key: i, x: x0, y: base - h, w: Math.max(0.5, x1 - x0), h: h, state: s.state };
      });
      // eslint-disable-next-line
    }, [d.attSegs, width, dom]);

    return html`<svg className="mm" ref=${ref} viewBox=${"0 0 " + width + " " + MM.h} height=${MM.h}
      onPointerDown=${down} onPointerMove=${move} onPointerUp=${up} onPointerCancel=${up}>
      <line x1=${PAD.left} x2=${width - PAD.right} y1=${base} y2=${base} stroke=${GRID} />
      ${bars.map(function (b) { return html`<rect key=${b.key} x=${b.x} y=${b.y} width=${b.w} height=${b.h} fill=${STATE_COLOR[b.state]} opacity="0.7" />`; })}
      ${d.sessions.map(function (s, i) {
        return html`<rect key=${"s" + i} x=${xf(s.start)} y=${base + 3} width=${Math.max(2, xf(s.end) - xf(s.start))} height="2.5" rx="1" fill=${ACCENT} opacity="0.8" />`;
      })}
      <rect className="mm-window" x=${xf(view.start)} y="1" width=${Math.max(2, xf(view.end) - xf(view.start))} height=${MM.h - 2} rx="3" />
    </svg>`;
  }

  window.FocusLedgerUI.timeline = Object.freeze({
    CATEGORY_COLOR, ChartPanel, LivePill, MIN_SPAN, SESSION_MIN, STATE_COLOR, STATE_LABEL,
    STATE_ORDER, StatTiles, Swatch, appColorOf, clamp, clock, fmtBytes, fmtCount, fmtDur,
    fmtDurLong, fmtWeight, overlap, useDerived,
  });
})();
