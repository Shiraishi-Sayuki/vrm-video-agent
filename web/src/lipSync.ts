// Viseme timeline -> VRM expression weights (aa, ih, ou, ee, oh).
// Mirrors audio/align.py's letter-cluster model; words carry absolute times
// (offset already applied by the planner), so evaluation is a lookup.
import type { WordTiming } from './types.js';

const VOWELS: Record<string, string> = {
  a: 'aa', i: 'ih', y: 'ih', e: 'ee', o: 'oh', u: 'ou',
};

export function wordViseme(word: string): string {
  const w = word.toLowerCase().replace(/[^a-z]/g, '');
  if (!w) return 'aa';
  if ('bmpm'.includes(w[0]!)) return 'ih';      // closure-ish
  if ('sfvxz'.includes(w[0]!)) return 'ih';     // sibilant
  for (const ch of w) {
    const v = VOWELS[ch];
    if (v) return v;
  }
  return 'aa';
}

export class LipSync {
  private readonly words: { start: number; end: number; viseme: string; word: string }[];
  constructor(words: WordTiming[]) {
    this.words = words.map((w) => ({
      start: w.start, end: Math.max(w.end, w.start + 0.06),
      viseme: w.viseme || wordViseme(w.word), word: w.word,
    }));
  }

  /** weights for the 5 visemes at local time t (already absolute in shot). */
  weights(t: number): Record<string, number> {
    const out: Record<string, number> = { aa: 0, ih: 0, ou: 0, ee: 0, oh: 0 };
    const active = this.words.filter((w) => t >= w.start - 0.02 && t <= w.end + 0.04);
    if (active.length === 0) return out;
    // co-articulation: current word dominant, previous blended out
    const cur = active[active.length - 1]!;
    const u = (t - cur.start) / Math.max(cur.end - cur.start, 0.01);
    const wCur = 0.55 + 0.45 * Math.sin(Math.PI * Math.min(1, Math.max(0, u)));
    out[cur.viseme] = Math.max(out[cur.viseme] ?? 0, wCur);
    if (active.length > 1) {
      const prev = active[active.length - 2]!;
      const fade = 1 - Math.min(1, Math.max(0, (t - cur.start) / 0.08));
      out[prev.viseme] = Math.max(out[prev.viseme] ?? 0, 0.5 * fade);
    }
    return out;
  }
}
