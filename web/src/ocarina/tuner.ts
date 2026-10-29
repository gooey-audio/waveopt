// Microphone pitch tracker for calibrating a printed ocarina: raw audio
// (no AGC / noise suppression), YIN every ~50 ms, steady-note detection.

import { SteadyNote, yin } from "./yin";

export interface Reading {
  hz: number | null;
  clarity: number;
  /** RMS level (0..1). */
  level: number;
  /** Median of the last steady window, when the note has settled. */
  steady: number | null;
}

export class MicTuner {
  private ctx: AudioContext | null = null;
  private stream: MediaStream | null = null;
  private analyser: AnalyserNode | null = null;
  private timer = 0;
  private buf = new Float32Array(4096);
  private note = new SteadyNote(0.6, 12);
  onReading: (r: Reading) => void = () => {};

  get running() {
    return this.ctx !== null;
  }

  async start() {
    if (this.ctx) return;
    this.stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: false, noiseSuppression: false, autoGainControl: false } });
    this.ctx = new AudioContext();
    const src = this.ctx.createMediaStreamSource(this.stream);
    this.analyser = this.ctx.createAnalyser();
    this.analyser.fftSize = this.buf.length;
    src.connect(this.analyser);
    this.timer = window.setInterval(() => this.tick(), 50);
  }

  stop() {
    clearInterval(this.timer);
    this.stream?.getTracks().forEach((t) => t.stop());
    void this.ctx?.close();
    this.ctx = null;
    this.stream = null;
    this.analyser = null;
    this.note.reset();
  }

  /** Forget the settled note (after capturing it). */
  resetSteady() {
    this.note.reset();
  }

  private tick() {
    if (!this.analyser || !this.ctx) return;
    this.analyser.getFloatTimeDomainData(this.buf);
    let s = 0;
    for (const x of this.buf) s += x * x;
    const level = Math.sqrt(s / this.buf.length);
    const p = level > 0.01 ? yin(this.buf, this.ctx.sampleRate, 150, 3000) : null;
    const ok = p && p.clarity > 0.85 ? p : null;
    this.note.push(this.ctx.currentTime, ok ? ok.hz : null);
    this.onReading({ hz: ok?.hz ?? null, clarity: p?.clarity ?? 0, level, steady: this.note.steady() });
  }
}
