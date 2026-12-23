// AudioContext supplies mono 16 kHz samples. Emit 240 ms of PCM per message.
class DictationProcessor extends AudioWorkletProcessor {
  constructor() {
    super();
    this.pcm = new Int16Array(3840);
    this.pos = 0;
    this.done = false;
    this.port.onmessage = () => {
      this.done = true;
      this.port.postMessage({ final: true, pcm: this.pcm.slice(0, this.pos).buffer });
    };
  }

  process(inputs) {
    if (this.done) return false;
    const input = inputs[0][0];
    if (input) {
      for (const sample of input) {
        this.pcm[this.pos++] = Math.max(-32768, Math.min(32767, Math.round(sample * 32768)));
        if (this.pos === this.pcm.length) {
          const pcm = this.pcm.buffer;
          this.port.postMessage({ pcm }, [pcm]);
          this.pcm = new Int16Array(3840);
          this.pos = 0;
        }
      }
    }
    return true; // Output remains silent.
  }
}
registerProcessor("dictation", DictationProcessor);
