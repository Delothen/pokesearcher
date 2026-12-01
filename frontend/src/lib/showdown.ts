import { api, type TeamMember } from '../api/client';
import { cap, genderForm } from './shared';

// The text format Pokémon Showdown's team importer accepts. Each Pokémon is a
// block, separated by a blank line:
//
//   Charizard (F) @ Choice Band
//   Ability: Blaze
//   Level: 50
//   Shiny: Yes
//   Tera Type: Fire
//   EVs: 252 Atk / 4 SpD / 252 Spe
//   Adamant Nature
//   IVs: 0 SpA
//   - Flamethrower
//   - Dragon Pulse
//
// Showdown matches names case-insensitively, so a PokéAPI slug ("charizard")
// imports as "Charizard" without issue. Only the lines the member actually has
// are written, so a bare name still exports as a minimal `Name, L50` block
// that Showdown fills in for you.
//
// IV / EVs are in Showdown's stat order: HP, Atk, Def, SpA, SpD, Spe.
const STAT_ORDER = 6;
const STAT_LABELS = ['HP', 'Atk', 'Def', 'SpA', 'SpD', 'Spe'];

function abilityName(
  ability?: string,
  hidden?: boolean,
  defaultAbility?: { name: string; is_hidden?: boolean }[],
): string | null {
  const name = (ability || '').replace(/-/g, ' ').trim();
  if (name) return name;
  // Fall back to the Pokémon's default (non-hidden) ability.
  const def = (defaultAbility || []).find((a) => !a.is_hidden);
  return def ? def.name.replace(/-/g, ' ') : null;
}

// `opts.game` (a game key like "scarlet-violet") is written as a Showdown
// team header, `=== [game] Team name ===`. Showdown ignores the unknown
// format, but parseShowdown reads it back so an import keeps the game.
export async function teamToShowdown(
  members: (TeamMember | null)[],
  opts?: { name?: string; game?: string },
): Promise<string> {
  const filled = (members || []).filter(
    (m): m is TeamMember => Boolean(m && m.name),
  );
  if (filled.length === 0) return '';

  // Fetch each member's detail in parallel, for its default ability (used
  // when the member has no explicitly chosen one). The backend caches these
  // lookups, so a handful of calls is cheap.
  const details = await Promise.all(
    filled.map(async (m) => {
      try {
        return await api.pokemon(m.name);
      } catch {
        return null;
      }
    }),
  );

  const header = opts?.game
    ? '=== [' + opts.game + '] ' + (opts.name || '').trim() + ' ===\n\n'
    : '';

  return header + filled
    .map((m, i) => {
      const detail = details[i];
      const lines: string[] = [];
      const level = m.level && m.level >= 1 ? m.level : 50;

      // Line 1: "Species (M) @ Item". Showdown's importer reads the item from
      // here (there is no "Item:" line) and the gender as "(M)" / "(F)".
      const gf = genderForm(m.name);
      let species = m.name
        .split('-')
        .map(cap)
        .join('-');
      let gender = '';
      if (gf) {
        // Meowstic / Indeedee / Basculegion: Female is the "-F" forme
        species = gf.female ? gf.other.replace(/-male$/, '-F') : gf.other.replace(/-female$/, '');
        species = species.split('-').map(cap).join('-');
        if (gf.female) species = species.replace(/-f$/i, '-F');
      } else if (m.gender === 'male' || m.gender === 'female') {
        gender = m.gender === 'female' ? ' (F)' : ' (M)';
      }
      const item = (m.item || '').replace(/-/g, ' ').trim();
      // a nickname goes first, the species in brackets: "Nick (Species) (F)"
      const nick = (m.nickname || '').replace(/[()@]/g, '').trim();
      lines.push(
        (nick ? nick + ' (' + species + ')' : species) + gender +
          (item ? ' @ ' + item : ''),
      );

      const ability = abilityName(
        m.ability, m.hidden, detail?.pokemon?.abilities,
      );
      if (ability) lines.push('Ability: ' + ability);
      lines.push('Level: ' + level);
      if (m.shiny) lines.push('Shiny: Yes');
      if (m.tera_type) lines.push('Tera Type: ' + cap(m.tera_type));

      // Showdown only reads labelled stats ("252 HP / 4 Atk"), and it
      // defaults EVs to 0 and IVs to 31, so write what differs from that.
      const evs = (m.evs || []).slice(0, STAT_ORDER);
      const evText = evs
        .map((v, k) => (v ? v + ' ' + STAT_LABELS[k] : ''))
        .filter(Boolean);
      if (evText.length) lines.push('EVs: ' + evText.join(' / '));

      if (m.nature) lines.push(cap(m.nature) + ' Nature');

      // This app treats an unset IV as 0, so zeros are written explicitly.
      const ivs = (m.ivs || [0, 0, 0, 0, 0, 0]).slice(0, STAT_ORDER);
      while (ivs.length < STAT_ORDER) ivs.push(0);
      const ivText = ivs
        .map((v, k) => (v !== 31 ? v + ' ' + STAT_LABELS[k] : ''))
        .filter(Boolean);
      if (ivText.length) lines.push('IVs: ' + ivText.join(' / '));

      for (const mv of (m.moves || [])) {
        const name = mv.replace(/-/g, ' ').trim();
        if (name) lines.push('- ' + name);
      }

      return lines.join('\n');
    })
    .join('\n\n');
}

// Write `text` out to the user's downloads folder as a `.txt` file they can
// paste into Showdown's "Import team" box (or open directly).
export function downloadText(filename: string, text: string) {
  const blob = new Blob([text], { type: 'text/plain' });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  URL.revokeObjectURL(url);
}

// Parse a Showdown team .txt (the format teamToShowdown writes) back into
// team members. `valid` is the set of known Pokémon slugs; blocks whose
// species isn't in it are skipped and returned in `skipped`.
const slug = (s: string) =>
  s.toLowerCase().replace(/['’.:%]/g, '').trim().replace(/\s+/g, '-');

export function parseShowdown(
  text: string,
  valid: Set<string>,
): { members: TeamMember[]; skipped: string[]; game?: string; name?: string } {
  const members: TeamMember[] = [];
  const skipped: string[] = [];
  // Optional header written by teamToShowdown: "=== [game] Team name ===".
  let game: string | undefined;
  let teamName: string | undefined;
  text = text.replace(/\r/g, '');
  const h = /^\s*===\s*(?:\[([^\]]*)\])?\s*(.*?)\s*===[^\n]*\n?/.exec(text);
  if (h) {
    if (h[1] && /^[a-z0-9-]+$/.test(h[1].trim())) game = h[1].trim();
    if (h[2]) teamName = h[2];
    text = text.slice(h[0].length);
  }
  const blocks = text.split(/\n\s*\n/);

  for (const block of blocks) {
    const lines = block.split('\n').map((l) => l.trim()).filter(Boolean);
    if (!lines.length) continue;
    if (members.length >= 6) break;

    // "Nick (Species) (F) @ Item"
    let head = lines[0];
    const m: TeamMember = { name: '' };
    const at = head.indexOf(' @ ');
    if (at >= 0) {
      m.item = slug(head.slice(at + 3));
      head = head.slice(0, at);
    }
    const g = /\s*\(([MF])\)\s*$/.exec(head);
    if (g) {
      m.gender = g[1] === 'F' ? 'female' : 'male';
      head = head.slice(0, g.index);
    }
    const sp = /^(.*)\(([^()]+)\)\s*$/.exec(head);
    let species = head;
    if (sp) {
      const nick = sp[1].trim();
      if (nick) m.nickname = nick;
      species = sp[2];
    }
    let name = slug(species);
    if (/^(meowstic|indeedee|basculegion)-f$/.test(name)) {
      name = name.slice(0, -1) + 'female';
    }
    if (!valid.has(name)) {
      skipped.push(species.trim());
      continue;
    }
    m.name = name;

    const moves: string[] = [];
    const evs = [0, 0, 0, 0, 0, 0];
    const ivs = [31, 31, 31, 31, 31, 31];
    const parseStats = (s: string, arr: number[]) => {
      for (const part of s.split('/')) {
        const p = /(\d+)\s*(HP|Atk|Def|SpA|SpD|Spe)/i.exec(part);
        if (!p) continue;
        const k = STAT_LABELS.findIndex((l) => l.toLowerCase() === p[2].toLowerCase());
        if (k >= 0) arr[k] = parseInt(p[1], 10);
      }
    };

    for (const line of lines.slice(1)) {
      if (line.startsWith('-')) {
        const mv = slug(line.replace(/^-\s*/, ''));
        if (mv && moves.length < 4) moves.push(mv);
      } else if (/^ability:/i.test(line)) {
        m.ability = slug(line.slice(8));
      } else if (/^level:/i.test(line)) {
        const n = parseInt(line.slice(6), 10);
        if (n >= 1 && n <= 100) m.level = n;
      } else if (/^shiny:/i.test(line)) {
        m.shiny = /yes/i.test(line);
      } else if (/^tera type:/i.test(line)) {
        m.tera_type = slug(line.slice(10));
      } else if (/^evs:/i.test(line)) {
        parseStats(line.slice(4), evs);
      } else if (/^ivs:/i.test(line)) {
        parseStats(line.slice(4), ivs);
      } else if (/ nature$/i.test(line)) {
        m.nature = slug(line.replace(/ nature$/i, ''));
      }
    }
    m.moves = moves;
    m.evs = evs;
    m.ivs = ivs;
    members.push(m);
  }
  return { members, skipped, game, name: teamName };
}
