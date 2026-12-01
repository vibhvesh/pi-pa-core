// AudioWorklet: mic Float32 @ device rate -> Int16 mono @ 12 kHz, 20 ms chunks.
class PcmDownsampler extends AudioWorkletProcessor {
  constructor(opts) {
    super();
    this.outRate = (opts.processorOptions && opts.processorOptions.outRate) || 12000;
    this.ratio = sampleRate / this.outRate;
    this.pos = 0; this.acc = 0; this.cnt = 0;
    this.chunk = Math.round(this.outRate * 0.02);
    this.buf = new Int16Array(this.chunk); this.n = 0; this.peak = 0;
  }
  process(inputs) {
    const ch = inputs[0] && inputs[0][0];
    if (!ch) return true;
    for (let i = 0; i < ch.length; i++) {
      this.acc += ch[i]; this.cnt++;           // box-filter average = cheap anti-alias
      this.pos += 1;
      if (this.pos >= this.ratio) {
        this.pos -= this.ratio;
        const v = Math.max(-1, Math.min(1, this.acc / this.cnt));
        this.acc = 0; this.cnt = 0;
        this.peak = Math.max(this.peak, Math.abs(v));
        this.buf[this.n++] = v * 32767;
        if (this.n === this.chunk) {
          this.port.postMessage({ pcm: this.buf.buffer, peak: this.peak }, [this.buf.buffer]);
          this.buf = new Int16Array(this.chunk); this.n = 0; this.peak = 0;
        }
      }
    }
    return true;
  }
}
registerProcessor('pcm-downsampler', PcmDownsampler);
