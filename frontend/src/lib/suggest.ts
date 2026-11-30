// Shared search-assist scorer (ported from the original site's suggest.js).
//
// Ranking tiers (higher = shown first):
//   exact match  >  starts with  >  a word starts with
//   >  close spelling (typo tolerant)  >  letters in order
// Inside a tier, shorter names come first, so the exact spelling is always on
// top and near-misses follow underneath. Returns 0 for "no match".

function norm(s: string): string {
  return String(s)
    .toLowerCase()
    .replace(/[\s_]+/g, '-')
    .replace(/[^a-z0-9\-]/g, '');
}

// Damerau-Levenshtein (adjacent swaps count as one typo), with early exit.
function distance(a: string, b: string, max: number): number {
  const la = a.length, lb = b.length;
  if (Math.abs(la - lb) > max) return max + 1;
  let prev2: number[] | null = null;
  let prev: number[] = [];
  let cur: number[] = [];
  for (let j = 0; j <= lb; j++) prev[j] = j;
  for (let i = 1; i <= la; i++) {
    cur = [i];
    let rowMin = i;
    for (let k = 1; k <= lb; k++) {
      const cost = a[i - 1] === b[k - 1] ? 0 : 1;
      let v = Math.min(prev[k] + 1, cur[k - 1] + 1, prev[k - 1] + cost);
      if (prev2 && i > 1 && k > 1 &&
          a[i - 1] === b[k - 2] && a[i - 2] === b[k - 1]) {
        v = Math.min(v, prev2[k - 2] + 1);
      }
      cur[k] = v;
      if (v < rowMin) rowMin = v;
    }
    if (rowMin > max) return max + 1;
    prev2 = prev;
    prev = cur;
  }
  return prev[lb];
}

function pack(tier: number, name: string): number {
  // shorter names win ties inside a tier
  return tier * 1000 + (999 - Math.min(name.length, 999));
}

// Alphabetical order inside a tier: the part of the name after the typed text
// becomes a number between 0 and 1, and the earlier in the alphabet the higher
// the score.
function packAlpha(tier: number, rest: string): number {
  let key = 0, scale = 1;
  for (let i = 0; i < Math.min(rest.length, 8); i++) {
    const c = rest.charCodeAt(i);
    let v: number;
    if (c >= 97 && c <= 122) v = c - 97 + 12;        // a-z
    else if (c >= 48 && c <= 57) v = c - 48 + 2;     // 0-9
    else v = 1;                                      // "-"
    scale /= 38;
    key += v * scale;
  }
  return tier * 1000 + 999 * (1 - key);
}

export function pksScore(rawName: string, rawQuery: string): number {
  const name = norm(rawName);
  const q = norm(rawQuery);
  if (!q) return 50;
  if (name === q) return pack(10, name);

  const words = name.split('-');

  // The query is the whole name a family of forms starts with.
  if (name.indexOf(q + '-') === 0) return packAlpha(9.5, name.slice(q.length));

  // The query is one whole word of the name ("mega" -> charizard-mega-x).
  if (words.length > 1 && words.indexOf(q) !== -1) return pack(9.5, name);
  if (name.indexOf(q) === 0) return pack(9, name);

  // Several words, in any order.
  const qWords = q.split('-').filter(Boolean);
  if (qWords.length > 1) {
    const free = words.slice();
    let all = true;
    for (let t = 0; t < qWords.length && all; t++) {
      let at = -1;
      for (let f = 0; f < free.length; f++) {
        if (free[f].indexOf(qWords[t]) === 0) { at = f; break; }
      }
      if (at === -1) all = false; else free.splice(at, 1);
    }
    if (all) return pack(free.length === 0 ? 9.6 : 8.5, name);
  }

  for (const w of words) {
    if (w.indexOf(q) === 0) return pack(8, name);
  }
  // (No "contains" tier: mid-word matches were too noisy — "pi" used to
  // surface Caterpie. A word starting with the query is the loosest tier.)

  // close spellings: allow more typos for longer queries
  const allowed = q.length <= 3 ? 0 : (q.length <= 6 ? 1 : 2);
  if (allowed > 0) {
    const d = distance(name, q, allowed);
    if (d <= allowed) return pack(6, name) - d * 100;
    const pd = distance(name.slice(0, q.length), q, allowed);
    if (pd <= allowed) return pack(5, name) - pd * 100;
    for (const word of words) {
      if (word.length >= 3 && distance(word, q, allowed) <= allowed) {
        return pack(4, name);
      }
    }
  }

  // letters appear in order ("tbolt" -> thunderbolt)
  if (q.length >= 5) {
    let qi = 0;
    for (let i = 0; i < name.length && qi < q.length; i++) {
      if (name[i] === q[qi]) qi++;
    }
    if (qi === q.length) return pack(3, name);
  }
  return 0;
}
