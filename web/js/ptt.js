// Push-to-talk client: mic capture -> /ws/ptt (PCM16 @ 12 kHz). See backend/pa/ptt.py for the protocol.
const RATE = 12000;

export class PttClient {
  constructor({ onState, onFloor, onLevel, getName, getPin }) {
    Object.assign(this, { onState, onFloor, onLevel, getName, getPin });
    this.state = 'idle'; this.ws = null; this.ctx = null; this.node = null; this.stream = null;
    this.wantTalk = false;
  }

  setState(s, info) { this.state = s; this.onState(s, info); }

  connect() {
    if (this.ws && this.ws.readyState <= 1) return;
    const proto = location.protocol === 'https:' ? 'wss' : 'ws';
    this.ws = new WebSocket(`${proto}://${location.host}/ws/ptt`);
    this.ws.binaryType = 'arraybuffer';
    this.ws.onopen = () => this.send({ t: 'hello', name: this.getName() || 'Guest', pin: this.getPin(), format: 'pcm16', rate: RATE });
    this.ws.onmessage = e => this.onMessage(JSON.parse(e.data));
    this.ws.onclose = () => { if (this.state === 'live') this.setState('idle'); setTimeout(() => this.connect(), 2000); };
    clearInterval(this._ping); this._ping = setInterval(() => this.send({ t: 'ping' }), 15000);
  }

  send(o) { if (this.ws && this.ws.readyState === 1) this.ws.send(JSON.stringify(o)); }

  onMessage(m) {
    if (m.t === 'granted') { if (this.wantTalk) this.setState('live'); else this.send({ t: 'release' }); }
    else if (m.t === 'busy') this.setState('busy', m.by);
    else if (m.t === 'released') { if (this.state === 'live' || this.state === 'req') this.setState('idle'); }
    else if (m.t === 'floor' || m.t === 'welcome') this.onFloor(m.floor);
    else if (m.t === 'error') this.setState('error', m.msg);
  }

  async ensureMic() {
    if (this.node) { if (this.ctx.state === 'suspended') await this.ctx.resume(); return; }
    if (!navigator.mediaDevices?.getUserMedia) throw new Error('Microphone needs HTTPS (open the https:// link)');
    this.stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true, channelCount: 1 } });
    this.ctx = new (window.AudioContext || window.webkitAudioContext)();
    const src = this.ctx.createMediaStreamSource(this.stream);
    const deliver = (pcm, peak) => {
      if (this.state === 'live' && this.ws?.readyState === 1) this.ws.send(pcm);
      this.onLevel(this.state === 'live' ? peak : 0);
    };
    if (this.ctx.audioWorklet) {
      await this.ctx.audioWorklet.addModule('/static/js/pcm-worklet.js');
      this.node = new AudioWorkletNode(this.ctx, 'pcm-downsampler', { processorOptions: { outRate: RATE } });
      this.node.port.onmessage = e => deliver(e.data.pcm, e.data.peak);
    } else { // old Safari fallback
      this.node = this.ctx.createScriptProcessor(2048, 1, 1);
      const ratio = this.ctx.sampleRate / RATE;
      this.node.onaudioprocess = e => {
        const i = e.inputBuffer.getChannelData(0), n = Math.floor(i.length / ratio), o = new Int16Array(n); let pk = 0;
        for (let k = 0; k < n; k++) { const v = Math.max(-1, Math.min(1, i[Math.floor(k * ratio)])); pk = Math.max(pk, Math.abs(v)); o[k] = v * 32767; }
        deliver(o.buffer, pk);
      };
    }
    src.connect(this.node);
    const mute = this.ctx.createGain(); mute.gain.value = 0; // keep graph running without echoing to speaker
    this.node.connect(mute).connect(this.ctx.destination);
  }

  async press() {
    this.wantTalk = true;
    try { await this.ensureMic(); } catch (e) { this.setState('error', e.message); return; }
    this.connect();
    if (!this.wantTalk) return;
    this.setState('req');
    this.send({ t: 'hello', name: this.getName() || 'Guest', pin: this.getPin(), format: 'pcm16', rate: RATE });
    this.send({ t: 'claim' });
  }

  release() {
    this.wantTalk = false;
    if (this.state === 'live' || this.state === 'req') this.send({ t: 'release' });
    if (this.state !== 'error') this.setState('idle');
  }
}
