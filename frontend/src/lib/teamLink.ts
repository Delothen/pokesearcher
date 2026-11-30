import type { TeamMember } from '../api/client';
import { DICT, type Dict } from './teamDict';

// Share links hold the team itself, so nothing is stored on the server and no
// account is involved. The team is packed into a few bytes (names become
// positions in the frozen tables of teamDict.ts, defaults are left out),
// compressed, and written URL-safe.
export interface LinkedTeam {
  name: string;
  game: string;
  members: TeamMember[];
}

const toB64u = (b: Uint8Array) => {
  let s = '';
  for (let i = 0; i < b.length; i++) s += String.fromCharCode(b[i]);
  return btoa(s).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
};
const fromB64u = (t: string) => {
  const s = atob(t.replace(/-/g, '+').replace(/_/g, '/'));
  const b = new Uint8Array(s.length);
  for (let i = 0; i < s.length; i++) b[i] = s.charCodeAt(i);
  return b;
};

/* eslint-disable @typescript-eslint/no-explicit-any */
async function run(data: Uint8Array, stream: any): Promise<Uint8Array> {
  const out = new Response(new Blob([data as BlobPart]).stream().pipeThrough(stream));
  return new Uint8Array(await out.arrayBuffer());
}

// ---- binary packing --------------------------------------------------------
const F = {
  nick: 1, item: 2, ability: 4, hidden: 8, shiny: 16, level: 32,
  ivs: 64, evs: 128, nature: 256, gender: 512, tera: 1024,
};

class Writer {
  b: number[] = [];
  v(n: number) {
    n = Math.max(0, Math.floor(n) || 0);
    while (n >= 128) { this.b.push((n % 128) | 128); n = Math.floor(n / 128); }
    this.b.push(n);
  }
  s(t: string) {
    const u = new TextEncoder().encode(t);
    this.v(u.length);
    for (const x of u) this.b.push(x);
  }
  // a name: its position + 1 in the table, or 0 followed by the plain text
  t(d: Dict, name: string) {
    const i = d.ix.get(name);
    if (i === undefined) { this.v(0); this.s(name); } else this.v(i + 1);
  }
}

class Reader {
  i = 0;
  constructor(public b: Uint8Array) {}
  v(): number {
    let n = 0, mul = 1;
    for (;;) {
      if (this.i >= this.b.length) throw new Error('end');
      const x = this.b[this.i++];
      n += (x & 127) * mul;
      if (x < 128) return n;
      mul *= 128;
    }
  }
  s(): string {
    const len = this.v();
    if (this.i + len > this.b.length) throw new Error('end');
    const t = new TextDecoder().decode(this.b.subarray(this.i, this.i + len));
    this.i += len;
    return t;
  }
  t(d: Dict): string {
    const n = this.v();
    if (n === 0) return this.s();
    if (n > d.list.length) throw new Error('bad');
    return d.list[n - 1];
  }
}

function pack(t: LinkedTeam): Uint8Array {
  const w = new Writer();
  w.s(t.name || '');
  w.t(DICT.game, t.game || '');
  const members = t.members.filter((m) => m && m.name).slice(0, 6);
  w.v(members.length);
  for (const m of members) {
    w.t(DICT.pokemon, m.name);
    const ivs = Array.isArray(m.ivs) && m.ivs.some((x) => x !== 31) ? m.ivs : null;
    const evs = Array.isArray(m.evs) && m.evs.some((x) => x !== 0) ? m.evs : null;
    let flags = 0;
    if (m.nickname) flags |= F.nick;
    if (m.item) flags |= F.item;
    if (m.ability) flags |= F.ability;
    if (m.hidden) flags |= F.hidden;
    if (m.shiny) flags |= F.shiny;
    if (typeof m.level === 'number') flags |= F.level;
    if (ivs) flags |= F.ivs;
    if (evs) flags |= F.evs;
    if (m.nature) flags |= F.nature;
    if (m.gender) flags |= F.gender;
    if (m.tera_type) flags |= F.tera;
    w.v(flags);
    if (flags & F.nick) w.s(m.nickname!);
    if (flags & F.item) w.t(DICT.item, m.item!);
    if (flags & F.ability) w.t(DICT.ability, m.ability!);
    if (flags & F.level) w.v(m.level!);
    if (ivs) { w.v(ivs.length); ivs.forEach((x) => w.v(x)); }
    if (evs) { w.v(evs.length); evs.forEach((x) => w.v(x)); }
    if (flags & F.nature) w.t(DICT.nature, m.nature!);
    if (flags & F.gender) w.t(DICT.gender, m.gender!);
    if (flags & F.tera) w.t(DICT.type, m.tera_type!);
    const mv = m.moves || [];
    w.v(mv.length);
    mv.forEach((x) => w.t(DICT.move, x));
  }
  return Uint8Array.from(w.b);
}

function unpack(bytes: Uint8Array): LinkedTeam {
  const r = new Reader(bytes);
  const name = r.s().slice(0, 64);
  const game = r.t(DICT.game).slice(0, 64);
  const count = Math.min(r.v(), 6);
  const members: TeamMember[] = [];
  for (let k = 0; k < count; k++) {
    const m: TeamMember = { name: r.t(DICT.pokemon) };
    const flags = r.v();
    if (flags & F.nick) m.nickname = r.s().slice(0, 18);
    if (flags & F.item) m.item = r.t(DICT.item);
    if (flags & F.ability) m.ability = r.t(DICT.ability);
    if (flags & F.hidden) m.hidden = true;
    if (flags & F.shiny) m.shiny = true;
    if (flags & F.level) m.level = r.v();
    if (flags & F.ivs) m.ivs = Array.from({ length: Math.min(r.v(), 6) }, () => r.v());
    if (flags & F.evs) m.evs = Array.from({ length: Math.min(r.v(), 6) }, () => r.v());
    if (flags & F.nature) m.nature = r.t(DICT.nature);
    if (flags & F.gender) m.gender = r.t(DICT.gender);
    if (flags & F.tera) m.tera_type = r.t(DICT.type);
    const n = Math.min(r.v(), 8);
    m.moves = Array.from({ length: n }, () => r.t(DICT.move));
    members.push(m);
  }
  if (!members.length) throw new Error('empty');
  return { name, game, members };
}

// ---- links -----------------------------------------------------------------
// 'a' = packed + compressed, 'b' = packed only (whichever is shorter).
// 'z' / 'j' are the older JSON links, still readable.
export async function encodeTeam(t: LinkedTeam): Promise<string> {
  const raw = pack(t);
  const CS = (globalThis as any).CompressionStream;
  if (CS) {
    try {
      const zipped = await run(raw, new CS('deflate-raw'));
      if (zipped.length < raw.length) return 'a' + toB64u(zipped);
    } catch { /* use the uncompressed form */ }
  }
  return 'b' + toB64u(raw);
}

export async function decodeTeam(data: string): Promise<LinkedTeam | null> {
  try {
    const kind = data[0];
    const bytes = fromB64u(data.slice(1));
    const inflate = async () => {
      const DS = (globalThis as any).DecompressionStream;
      if (!DS) throw new Error('no decompression');
      return run(bytes, new DS('deflate-raw'));
    };
    if (kind === 'b') return unpack(bytes);
    if (kind === 'a') return unpack(await inflate());
    if (kind === 'z' || kind === 'j') {
      const raw = kind === 'z' ? await inflate() : bytes;
      const o = JSON.parse(new TextDecoder().decode(raw));
      if (!o || !Array.isArray(o.m)) return null;
      const members: TeamMember[] = o.m
        .filter((m: any) => m && typeof m.name === 'string' && m.name)
        .slice(0, 6);
      if (!members.length) return null;
      return {
        name: typeof o.n === 'string' ? o.n.slice(0, 64) : 'Shared team',
        game: typeof o.g === 'string' ? o.g.slice(0, 64) : '',
        members,
      };
    }
    return null;
  } catch {
    return null;
  }
}

export const teamLinkUrl = (data: string) => location.origin + '/team/link/' + data;
