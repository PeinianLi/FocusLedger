/* Live dashboard only. No remote speech service or recording storage. */
(function () {
  "use strict";

  async function request(action, token, pcm) {
    const response = await fetch("/api/analyst/dictation", {
      method: "POST", mode: "same-origin", redirect: "error", cache: "no-store",
      headers: { "Content-Type": "application/octet-stream",
        "X-Dictation-Action": action, "X-Dictation-Token": token || "" },
      body: pcm || new ArrayBuffer(0), keepalive: action === "cancel",
      signal: AbortSignal.timeout(15000)
    });
    if (response.status === 404) throw Error("请重新启动 FocusLedger 看板以启用语音输入。");
    const result = await response.json();
    if (response.status === 403 && result.error === "unexpected origin") {
      throw Error("看板拒绝了请求来源。请从新版看板的本机地址打开，旧托盘需重启后生效。");
    }
    if (!response.ok) throw Error(result.error || "本地语音服务暂时不可用。");
    return result;
  }

  function release(stream) {
    if (stream) stream.getTracks().forEach(track => track.stop());
  }

  class Dictation {
    constructor(onState, onText, onEnd) {
      this.onState = onState;
      this.onText = onText;
      this.onEnd = onEnd;
      this.closed = false;
      this.stopping = false;
      this.pending = 0;
      this.queue = Promise.resolve();
      this.lastText = "";
    }

    async start() {
      if (!navigator.mediaDevices?.getUserMedia || !window.AudioWorkletNode || !window.AudioContext) {
        this.close("当前环境无法使用麦克风，请用 Chrome 或 Edge 打开本机看板。");
        return;
      }
      try {
        this.onState("preparing");
        this.context = new AudioContext({ sampleRate: 16000 });
        await this.context.resume();
        if (this.closed) return;
        await this.context.audioWorklet.addModule("/static/dictation-worklet.js");
        if (this.closed) return;
        this.onState("permission");
        const stream = await navigator.mediaDevices.getUserMedia({
          audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true }, video: false
        });
        if (this.closed) { release(stream); return; }
        this.stream = stream;
        const track = stream.getAudioTracks()[0];
        track.onended = () => this.close("麦克风已断开，已保留识别到的文字。");
        this.onState("loading");
        // Buffer initial speech in memory while the local model is loading.
        this.source = this.context.createMediaStreamSource(stream);
        this.node = new AudioWorkletNode(this.context, "dictation", { channelCount: 1, channelCountMode: "explicit" });
        this.node.onprocessorerror = () => this.close("麦克风处理失败，请重试。");
        this.node.port.onmessage = ev => this.enqueue(ev.data);
        this.queue = request("start").then(info => {
          this.token = info.token;
          if (this.closed) { this.discard(); return; }
          if (!this.stopping) this.onState("listening");
        }).catch(err => this.failure(err));
        this.source.connect(this.node).connect(this.context.destination);
        this.limit = setTimeout(() => this.stop(), 120000);
      } catch (err) {
        const messages = {
          NotAllowedError: "没有麦克风权限。请在地址栏的网站设置中允许麦克风，再试一次。",
          NotFoundError: "没有检测到麦克风，请检查输入设备。",
          NotReadableError: "麦克风可能被占用，请检查系统的声音设置。"
        };
        this.close(messages[err.name] || "无法启动语音输入，请检查浏览器和麦克风。");
      }
    }

    enqueue({ pcm, final }) {
      if (this.closed) return;
      if (final) this.releaseAudio();
      if (++this.pending > 50) { this.close("本机识别响应过慢，请稍后重试。"); return; }
      this.queue = this.queue.then(async () => {
        if (this.closed) return;
        const reply = await request(final ? "finish" : "audio", this.token, pcm);
        this.pending--;
        if (this.closed) return;
        if (reply.text && reply.text !== this.lastText) {
          this.lastText = reply.text;
          this.onText(reply.text);
        }
        if (final) {
          this.token = null;
          this.close(this.lastText ? "" : "没有听清，请靠近麦克风再试一次。");
        }
      }).catch(err => this.failure(err));
    }

    failure(error) {
      this.close(error.name === "Error" ? error.message : "无法连接本地语音服务，请检查看板是否仍在运行。");
    }

    stop() {
      if (this.closed || this.stopping) return;
      if (!this.node) { this.close(""); return; }
      this.stopping = true;
      this.onState("finishing");
      clearTimeout(this.limit);
      this.node.port.postMessage("flush");
      release(this.stream);
      this.flushTimer = setTimeout(() => this.close("听写已停止，已保留识别到的文字。"), 2500);
    }

    releaseAudio() {
      clearTimeout(this.limit);
      clearTimeout(this.flushTimer);
      release(this.stream);
      if (this.node) {
        this.node.port.close();
        this.node.disconnect();
        this.node = null;
      }
      if (this.source) this.source.disconnect();
      if (this.context && this.context.state !== "closed") this.context.close().catch(() => {});
      this.context = this.stream = this.source = null;
    }

    discard() {
      if (this.token) request("cancel", this.token).catch(() => {});
      this.token = null;
    }

    close(message) {
      if (this.closed) return;
      this.closed = true;
      this.releaseAudio();
      this.discard();
      this.onEnd(message);
    }
  }

  window.FocusLedgerDictation = Dictation;
})();
