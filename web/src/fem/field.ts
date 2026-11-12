// The horn-fem velocity field: per frequency (and per ⅓-octave band) the RMS
// normal velocity of every structural node, in dB re 1 µm/s, packed as
// little-endian u16 (`dB = u16 · scale_db + offset_db`) and base64 encoded.

export interface FieldJson {
  encoding: "u16le";
  scale_db: number;
  offset_db: number;
  nodes: number;
  n_freqs: number;
  v_db: string;
  min_db: number;
  max_db: number;
  bands: { centres_hz: number[]; edges_hz: [number, number][]; v_db: string };
}

export function decodeU16(b64: string): Uint16Array {
  const bin = atob(b64);
  const out = new Uint16Array(bin.length >> 1);
  for (let i = 0; i < out.length; i++) out[i] = bin.charCodeAt(2 * i) | (bin.charCodeAt(2 * i + 1) << 8);
  return out;
}

export class Field {
  readonly nodes: number;
  readonly nFreqs: number;
  readonly nBands: number;
  readonly maxDb: number;
  /** dB of a clamped (zero-velocity) node. */
  readonly floor: number;
  private freq: Uint16Array;
  private band: Uint16Array;

  constructor(private json: FieldJson) {
    this.nodes = json.nodes;
    this.freq = decodeU16(json.v_db);
    this.band = decodeU16(json.bands.v_db);
    this.nFreqs = this.freq.length / this.nodes;
    this.nBands = this.band.length / this.nodes;
    this.maxDb = json.max_db;
    this.floor = json.offset_db;
  }

  /** dB per node at frequency (or band) index `i`. */
  frame(i: number, bands = false): Float32Array {
    const src = bands ? this.band : this.freq;
    const out = new Float32Array(this.nodes);
    const { scale_db: s, offset_db: o } = this.json;
    for (let k = 0; k < this.nodes; k++) out[k] = src[i * this.nodes + k] * s + o;
    return out;
  }

  /** Largest dB of a frame, ignoring clamped (zero-velocity) nodes. */
  static peak(frame: Float32Array, floor: number): { db: number; node: number } {
    let db = -Infinity, node = -1;
    frame.forEach((v, k) => {
      if (v > floor && v > db) {
        db = v;
        node = k;
      }
    });
    return { db, node };
  }
}
