/* FocusLedger: Conversation state, polling, dictation and keyboard interaction. */
(function () {
  "use strict";

  const { useState, useEffect, useRef, useLayoutEffect } = React;
  const html = htm.bind(React.createElement);
  const { SUGGESTED_QUESTIONS, postJson, jsonResponse, readFlag, writeFlag, ChangeLog, MemoryPanel, AnalystRun } = window.FocusLedgerUI.answers;

  function AnalystPanel(props) {
    var mState = useState(null); var models = mState[0], setModels = mState[1];
    var selState = useState(""); var model = selState[0], setModel = selState[1];
    var qState = useState(""); var question = qState[0], setQuestion = qState[1];
    var jobState = useState(null); var job = jobState[0], setJob = jobState[1];
    var histState = useState([]); var history = histState[0], setHistory = histState[1];
    var memoryState = useState(0); var memoryVersion = memoryState[0], setMemoryVersion = memoryState[1];
    function refreshMemory() { setMemoryVersion(function (v) { return v + 1; }); }
    function undoMemory(id) {
      postJson("/api/memory/log/" + encodeURIComponent(id) + "/undo", {})
        .then(function (undone) {
          setHistory(function (runs) {
            return runs.map(function (run) {
              return Object.assign({}, run, { memory_changes: (run.memory_changes || []).map(function (c) {
                return c.id === id ? undone : c;
              }) });
            });
          });
          refreshMemory();
        })
        .catch(function (err) { setError(String(err.message || err)); });
    }
    var [conversationId, setConversationId] = useState(null);
    var [conversationReady, setReady] = useState(false);
    var [submitting, setSubmitting] = useState(false);
    var [before, setBefore] = useState(null);
    var [paging, setPaging] = useState(false);
    var threadRef = useRef(null), scrollAnchor = useRef(null);
    function restored(payload) {
      return payload.turns.slice().reverse().map(function (turn) {
        return Object.assign({}, turn, {status:"done", restored:true});
      });
    }
    function loadEarlier() {
      if (paging || !before || !conversationId) return;
      setPaging(true);
      fetch("/api/analyst/conversation?id=" + encodeURIComponent(conversationId)
        + "&before=" + encodeURIComponent(before), {cache:"no-store"})
        .then(jsonResponse).then(function (payload) {
          var el = threadRef.current;
          if (el) scrollAnchor.current = el.scrollHeight - el.scrollTop;
          setHistory(function (runs) { return runs.concat(restored(payload)); });
          setBefore(payload.before || null);
        }).catch(function () { setError("无法读取更早的对话，请刷新后重试。"); })
          .finally(function () { setPaging(false); });
    }
    var errState = useState(null); var error = errState[0], setError = errState[1];

    useEffect(function () {
      var alive = true;
      fetch("/api/analyst/conversation", {cache:"no-store"}).then(jsonResponse).then(function (payload) {
        if (!alive) return;
        setConversationId(payload.conversation_id);
        setHistory(restored(payload));
        setBefore(payload.before || null);
        if (payload.active) setJob(payload.active);
        setReady(true);
      }).catch(function (err) {
        if (alive) setError("主对话暂时无法恢复，请刷新重试。" + String(err.message || err));
      });
      return function () { alive = false; };
    }, []);

    useEffect(function () {
      fetch("/api/analyst/models", { cache: "no-store" })
        .then(function (r) { return r.json(); })
        .then(function (payload) {
          setModels(payload);
          var installed = payload.models || [];
          setModel(installed.indexOf(payload.default) >= 0 ? payload.default : (installed[0] || ""));
        })
        .catch(function (e) { setModels({ available: false, models: [], detail: String(e.message || e) }); });
    }, []);

    // Expire mail and screen evidence without discarding ordinary activity answers.
    useEffect(function () {
      var expires = history.filter(function (r) { return (r.mail || r.screen) && r.expiresAt; })
        .map(function (r) { return r.expiresAt; });
      if (!expires.length) return;
      var timer = setTimeout(function () {
        setHistory(function (runs) {
          return runs.filter(function (r) { return !r.mail || r.expiresAt > Date.now(); }).map(function (r) {
            return r.screen && r.expiresAt <= Date.now() ? Object.assign({}, r, { screen: null }) : r;
          });
        });
      }, Math.max(0, Math.min.apply(null, expires) - Date.now()));
      return function () { clearTimeout(timer); };
    }, [history]);

    // Poll the running job; each snapshot re-arms the timer until it settles.
    useEffect(function () {
      if (!job || job.status !== "running") return;
      var alive = true;
      var timer = setTimeout(function () {
        fetch("/api/analyst/jobs/" + job.id, { cache: "no-store" })
          .then(function (r) { if (!r.ok) throw new Error("HTTP " + r.status); return r.json(); })
          .then(function (snap) {
            if (!alive) return;
            if (snap.status === "running") { setJob(snap); return; }
            setJob(null);
            if (snap.mail || snap.screen) snap.expiresAt = Date.now() + 600000;
            if ((snap.memory_changes || []).length) refreshMemory();
            setHistory(function (h) {
              // The final turn may have committed just as a tab was refreshed.
              if (snap.turn_id && h.some(function (r) { return r.id === snap.turn_id; })) return h;
              return [snap].concat(h);
            });
          })
          .catch(function (e) { if (alive) { setError(String(e.message || e)); setJob(null); } });
      }, 900);
      return function () { alive = false; clearTimeout(timer); };
    }, [job]);

    var foldState = useState(function () { return location.hash !== "#analyst" && !readFlag("fl.analyst.expanded"); });
    useEffect(function () {
      if (location.hash === "#analyst") window.scrollTo(0, 0);
    }, []);
    var folded = foldState[0], setFolded = foldState[1];
    useLayoutEffect(function () {
      var el = threadRef.current;
      if (!el) return;
      if (scrollAnchor.current != null) {
        el.scrollTop = el.scrollHeight - scrollAnchor.current;
        scrollAnchor.current = null;
      } else {
        // Start at the newest answer. A long weekly table should open at its first line.
        var latest = el.lastElementChild;
        if (latest) el.scrollTop = Math.min(el.scrollHeight - el.clientHeight, latest.offsetTop);
      }
    }, [folded, history.length, !!job]);
    function toggleFold() { cancelVoice(); setFolded(!folded); writeFlag("fl.analyst.expanded", folded); }

    // A decided proposal replaces its copy in whichever run holds it.
    function patchProposals(match, fields) {
      function patch(run) {
        if (!run || !(run.proposals || []).some(match)) return run;
        return Object.assign({}, run, { proposals: run.proposals.map(function (p) {
          return match(p) ? Object.assign({}, p, fields) : p;
        }) });
      }
      setJob(patch);
      setHistory(function (h) { return h.map(patch); });
    }
    function updateProposal(updated) {
      patchProposals(function (p) { return p.id === updated.id; }, updated);
    }
    function changeUndone(changeId) {
      patchProposals(function (p) { return p.change_id === changeId; }, { status: "undone" });
      if (props.onChanged) props.onChanged();
    }

    var inputRef = useRef(null), composing = useRef(false), voice = useRef(null);
    var phaseState = useState(""), phase = phaseState[0], setPhase = phaseState[1];
    var noticeState = useState(""), voiceNotice = noticeState[0], setVoiceNotice = noticeState[1];
    var listening = !!phase, working = !!job || submitting, busy = working || listening;
    useEffect(function () {
      if (!props.draft || !conversationReady || busy) return;
      if (!question.trim()) {
        setQuestion(props.draft);
        setFolded(false);
        requestAnimationFrame(function () { if (inputRef.current) inputRef.current.focus(); });
      } else {
        setError("输入框还有草稿。保留原文，清空后可重新点击提示。");
      }
      props.onDraft("");
    }, [props.draft, conversationReady, busy]);
    var canFinish = phase === "listening" || phase === "loading";
    var micLabel = !listening ? "开始语音输入" : canFinish ? "停止语音输入" : "取消语音输入";
    var voiceLabels = {
      preparing: "正在准备麦克风…", permission: "请允许浏览器使用麦克风",
      loading: "正在听写 · 首次加载本地模型…", listening: "正在听写 · 中英文 · 最长 2 分钟",
      finishing: "正在整理最后几个字…"
    };

    function cancelVoice() {
      var current = voice.current;
      if (current) {
        current.cancel = true;
        current.engine.close("");
      }
    }

    useEffect(function () {
      function hidden() { if (document.hidden) cancelVoice(); }
      document.addEventListener("visibilitychange", hidden);
      window.addEventListener("pagehide", cancelVoice);
      return function () {
        document.removeEventListener("visibilitychange", hidden);
        window.removeEventListener("pagehide", cancelVoice);
        var current = voice.current;
        voice.current = null;
        if (current) current.engine.close("");
      };
    }, []);

    function toggleVoice() {
      if (voice.current) { voice.current.engine.stop(); return; }
      if (busy || !conversationReady || !inputRef.current) return;
      if (!window.FocusLedgerDictation) { setVoiceNotice("请重新加载本机看板。"); return; }
      var field = inputRef.current;
      var start = field.selectionStart, end = field.selectionEnd;
      var room = field.maxLength - question.length + end - start;
      if (room <= 0) { setVoiceNotice("输入已满，请先删减文字。"); return; }

      var current = { draft: question, caret: end, cancel: false, submit: false, full: false };
      setVoiceNotice("");
      voice.current = current;
      field.focus();
      current.engine = new window.FocusLedgerDictation(setPhase, function (text) {
        // Streaming results replace only the selected range. Never append a partial twice.
        var insert = text.slice(0, room).replace(/[\uD800-\uDBFF]$/, "");
        current.full = text.length > room;
        current.draft = question.slice(0, start) + insert + question.slice(end);
        current.caret = start + insert.length;
        setQuestion(current.draft);
        if (current.full) current.engine.stop();
      }, function (message) {
        if (voice.current !== current) return;
        voice.current = null;
        setPhase("");
        if (current.cancel) {
          setQuestion(question);
          current.caret = end;
          setVoiceNotice("已取消听写");
        } else {
          setVoiceNotice(current.full ? "已达到 1000 字上限，请检查内容。" : message);
          if (current.submit && !message && !current.full) { ask(current.draft); return; }
        }
        requestAnimationFrame(function () {
          if (inputRef.current === field && !document.hidden && !voice.current) {
            field.focus();
            field.setSelectionRange(current.cancel ? start : current.caret, current.caret);
          }
        });
      });
      current.engine.start();
    }

    function submitDraft() {
      if (voice.current) {
        if (canFinish) {
          voice.current.submit = true;
          voice.current.engine.stop();
        }
      } else if (!composing.current) {
        ask();
      }
    }

    function inputKeyDown(ev) {
      if (ev.nativeEvent.isComposing || composing.current || ev.keyCode === 229) return;
      if (ev.key === "Escape" && voice.current) {
        ev.preventDefault();
        cancelVoice();
        return;
      }
      if (ev.key !== "Enter" || ev.shiftKey) return;
      ev.preventDefault();
      if (!ev.repeat) submitDraft();
    }

    function ask(text, source) {
      var q = String(text == null ? question : text).trim();
      if (!q || busy || !conversationReady) return;
      setError(null);
      setSubmitting(true);
      var lastList = history.find(function (h) { return h.mail && h.items && h.items.length && !h.excerpt; });
      if (!source && lastList && /第\s*[0-9]+\s*封/.test(q)) source = lastList.id;
      postJson("/api/analyst/ask", { question: q, model: model || null, screen_review: !!props.screenAllowed || /截图|截屏|看图|画面/.test(q), resume: true, conversation_id: conversationId, mail_parent: source || null })
        .then(function (snapshot) {
          setConversationId(snapshot.conversation_id);
          if (snapshot.status === "running") {
            setJob(snapshot);
          } else {
            if (snapshot.mail || snapshot.screen) snapshot.expiresAt = Date.now() + 600000;
            setHistory(function (runs) { return [snapshot].concat(runs); });
          }
          setQuestion("");
        })
        .catch(function (e) { setError(String(e.message || e)); })
        .finally(function () { setSubmitting(false); });
    }

    function readMail(source, number) {
      ask("请读第" + number + "封邮件，概括正文、需要我做的事和明确提到的日期。", source);
    }
    var unavailable = models && !models.available;
    return html`<section id="analyst" className=${"panel analyst" + (folded ? " folded" : "")}>
      <header>
        <h2>
          <button type="button" className="fold-btn" aria-expanded=${!folded} onClick=${toggleFold}
            title=${folded ? "Show the analyst" : "Hide the analyst"}>${folded ? "+" : "-"}</button>
          主对话 <span>本机续聊 · 修改记录需确认</span>
        </h2>
        ${!folded && models && models.models && models.models.length ? html`<div className="controls">
          <span className="hint">模型</span>
          <select className="date-select" value=${model} disabled=${busy} aria-label="Model"
            onChange=${function (ev) { setModel(ev.target.value); }}>
            ${models.models.map(function (m) { return html`<option key=${m} value=${m}>${m}${m === models.default ? " · default" : ""}</option>`; })}
          </select>
        </div>` : null}
        ${folded && (busy || history.length) ? html`<span className="hint">${busy ? "working…" : history.length + " answer(s) hidden"}</span>` : null}
      </header>
      ${folded ? null : html`<div>
      ${unavailable ? html`<div className="warn-note">
        本地模型暂不可用。上周回顾和游戏、娱乐时长仍可直接查询。</div>` : null}
      <div className="fl-thread" ref=${threadRef} aria-label="主对话记录" tabIndex="0">
        ${before && html`<button type="button" className="chip fl-earlier" disabled=${paging || busy}
          onClick=${loadEarlier}>${paging?"读取中…":"查看更早的对话"}</button>`}
        ${!conversationReady && !error ? html`<p className="hint">正在接续本机对话…</p>` : null}
        ${history.slice().reverse().map(function (h, i) {
          return html`<${AnalystRun} key=${h.id} job=${h} screenAllowed=${props.screenAllowed} collapsed=${i < history.length - 3}
            onReadMail=${readMail} busy=${busy} onDate=${props.onDate} dates=${props.dates}
            onProposal=${updateProposal} onUndoMemory=${undoMemory} onChanged=${props.onChanged} />`;
        })}
        ${job ? html`<${AnalystRun} job=${job} screenAllowed=${props.screenAllowed} onDate=${props.onDate} dates=${props.dates}
          onProposal=${updateProposal} onUndoMemory=${undoMemory} onChanged=${props.onChanged} />` : null}
      </div>
      <div className="mail-shortcuts">
        ${props.screenAllowed ? html`<button type="button" className="chip" disabled=${busy||!conversationReady}
          onClick=${function () {ask("结合截图，今天我具体做了些什么？");}}>看图回顾今天</button>` : null}
        <a href="#privacy">${props.screenAllowed ? "本机看图已开" : "看图权限"}</a>
        <span>${props.screenAllowed ? "问今天或昨天做了什么时会抽样，输入「不用截图」可跳过。" : "开启截图采集和 AI 只读看图后，可结合画面回顾今天。"}</span>
      </div>
      <div className="mail-shortcuts">
        <button type="button" className="chip" disabled=${busy||!conversationReady} onClick=${function () {ask("上周我都干了些啥？");}}>回顾上周</button>
        <button type="button" className="chip" disabled=${busy||!conversationReady} onClick=${function () {ask("上周我每天用在娱乐上多久，都玩了哪些游戏？");}}>娱乐和游戏</button>
        <button type="button" className="chip" disabled=${busy||!conversationReady} onClick=${function () {ask("昨天有什么邮件吗？");}}>昨天有什么邮件？</button>
        <button type="button" className="chip" disabled=${busy||!conversationReady} onClick=${function () {ask("总结今天的邮件，有哪些待办？");}}>今天的邮件待办</button>
        <a href="#privacy">邮件权限</a>
        <span>查信仅限已绑定邮箱。查列表读取标题，摘要和追问按需读取正文片段。邮件问答不存入对话。</span>
      </div>
      <form className=${"ask-row analyst-compose" + (listening ? " listening" : "")}
        onSubmit=${function (ev) { ev.preventDefault(); submitDraft(); }}>
        <textarea rows="2" ref=${inputRef} value=${question} disabled=${working || !conversationReady}
          aria-label="向 AI 分析提问" aria-describedby="analyst-input-hint" readOnly=${listening} maxLength="1000"
          placeholder=${listening ? "语音会显示在这里…" : conversationId
            ? "继续提问，或输入「读第 2 封邮件」" : "输入问题，或点击麦克风说话…"}
          onChange=${function (ev) { setQuestion(ev.target.value); setVoiceNotice(""); }}
          onCompositionStart=${function () { composing.current = true; }}
          onCompositionEnd=${function () { composing.current = false; }}
          onKeyDown=${inputKeyDown}></textarea>
        <div className="compose-controls">
          <button type="button" className="compose-mic" aria-pressed=${listening}
            title=${micLabel} aria-label=${micLabel} disabled=${working || !conversationReady || phase === "finishing"}
            onClick=${toggleVoice}>
            ${listening ? html`<svg width="21" height="21" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
              <rect x="5" y="5" width="14" height="14" rx="3"/></svg>`
              : html`<svg width="21" height="21" viewBox="0 0 24 24" fill="none" stroke="currentColor"
                strokeWidth="1.8" strokeLinecap="round" aria-hidden="true">
                <rect x="8.5" y="2" width="7" height="13" rx="3.5"/>
                <path d="M5 10v1.5a7 7 0 0 0 14 0V10M12 18.5V22"/></svg>`}
          </button>
          <button type="submit" className="compose-send" aria-label="发送问题" title="发送问题 (Enter)"
            disabled=${working || !conversationReady || (listening ? !canFinish : !question.trim())}>
            ${working ? html`<span className="spinner"></span>`
              : html`<svg width="21" height="21" viewBox="0 0 24 24" fill="none" stroke="currentColor"
                strokeWidth="2.3" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                <path d="M12 20V4M5 11l7-7 7 7"/></svg>`}
          </button>
        </div>
      </form>
      <div className="compose-hint" id="analyst-input-hint">
        <span role="status" aria-live="polite" className=${listening ? "voice-active" : voiceNotice ? "voice-note" : ""}>
          ${voiceLabels[phase] || voiceNotice || "本机语音识别 · 不保存录音"}</span>
        <span>${listening ? "点停止可编辑 · Esc 取消" : "Enter 发送 · Shift + Enter 换行"}</span>
      </div>
      ${conversationReady && !busy && !conversationId ? html`<div className="suggest">
        ${SUGGESTED_QUESTIONS.map(function (q) {
          return html`<button key=${q} type="button" className="chip" disabled=${unavailable}
            onClick=${function () { ask(q); }}>${q}</button>`;
        })}
      </div>` : null}
      ${error ? html`<div className="error-banner">${error}</div>` : null}
      <${MemoryPanel} version=${memoryVersion} onChanged=${refreshMemory} />
      <${ChangeLog} refreshKey=${props.refreshKey} onUndone=${changeUndone} />
      </div>`}
    </section>`;
  }

  window.FocusLedgerUI.conversation = Object.freeze({
    AnalystPanel,
  });
})();
