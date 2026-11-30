import { useLayoutEffect, useRef } from 'react';
import megaSymbol from '../assets/mega-symbol.png';
import dynamaxSymbol from '../assets/dynamax.png';
import omegaSymbol from '../assets/primal-omega.png';
import alphaSymbol from '../assets/primal-alpha.png';
import { cap } from '../lib/shared';
import { pokemonDisplayName } from '../lib/slugLabel';
import { TypeBadges } from './TypeBadge';
import { ItemIcon } from './ItemIcon';
import type { FilterEntry, TeamMember } from '../api/client';

// The corner *symbol* for a form kind (`f` in the pokemon filter data). A
// symbol, not the word, keeps the corner badge small. Kinds with no battle
// gimmick (base / other / regional / gender) get no badge.
const GIMMICK: Record<string, string> = {
  mega: 'MEGA',
  gmax: 'GMAX',
};

// Tera crystal icons downloaded from Bulbapedia by `manage.py fetch_tera_icons`
// into assets/tera/<type>.png (nothing is drawn for a type without a file).
const TERA_ICONS = import.meta.glob('../assets/tera/*.png', {
  eager: true, import: 'default',
}) as Record<string, string>;
function teraIcon(type: string): string | undefined {
  return TERA_ICONS['../assets/tera/' + type + '.png'];
}

// Crops transparent padding off a sprite so every Pokémon fills its box equally.
// Trimmed results are remembered (memory + localStorage) per original URL, so a
// sprite seen before is rendered already trimmed on first paint — no resize.
const trimMem = new Map<string, string>();
function getTrim(src: string): string | undefined {
  const m = trimMem.get(src);
  if (m) return m;
  try {
    const v = localStorage.getItem('ps-trim:' + src);
    if (v) { trimMem.set(src, v); return v; }
  } catch { /* storage blocked */ }
  return undefined;
}
function setTrim(src: string, url: string) {
  trimMem.set(src, url);
  try { localStorage.setItem('ps-trim:' + src, url); } catch { /* full / blocked */ }
}

function trimSprite(img: HTMLImageElement, orig: string) {
  if (img.dataset.trimmed || trimMem.has(orig)) { img.dataset.ready = '1'; return; }
  img.dataset.trimmed = '1';
  try {
    const w = img.naturalWidth, h = img.naturalHeight;
    if (!w || !h) { img.dataset.ready = '1'; return; }
    const c = document.createElement('canvas');
    c.width = w; c.height = h;
    const ctx = c.getContext('2d')!;
    ctx.drawImage(img, 0, 0);
    const d = ctx.getImageData(0, 0, w, h).data;
    let x0 = w, y0 = h, x1 = -1, y1 = -1;
    for (let y = 0; y < h; y++) {
      for (let x = 0; x < w; x++) {
        if (d[(y * w + x) * 4 + 3] > 10) {
          if (x < x0) x0 = x;
          if (x > x1) x1 = x;
          if (y < y0) y0 = y;
          if (y > y1) y1 = y;
        }
      }
    }
    if (x1 < 0) { img.dataset.ready = '1'; return; }
    const tw = x1 - x0 + 1, th = y1 - y0 + 1;
    if (tw === w && th === h) { setTrim(orig, orig); img.dataset.ready = '1'; return; }
    const t = document.createElement('canvas');
    t.width = tw; t.height = th;
    t.getContext('2d')!.drawImage(c, x0, y0, tw, th, 0, 0, tw, th);
    const url = t.toDataURL('image/png');
    setTrim(orig, url);
    img.src = url;
  } catch {
    /* cross-origin canvas blocked: leave the sprite as is */
    img.dataset.ready = '1';
  }
}

// A name that shrinks its font until it fits on one line.
function FitName({ text }: { text: string }) {
  const ref = useRef<HTMLSpanElement>(null);
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    const fit = () => {
      el.style.fontSize = '';
      let size = parseFloat(getComputedStyle(el).fontSize);
      while (el.scrollWidth > el.clientWidth && size > 8) {
        size -= 0.5;
        el.style.fontSize = size + 'px';
      }
    };
    fit();
    const ro = new ResizeObserver(fit);
    ro.observe(el);
    return () => ro.disconnect();
  }, [text]);
  return <span ref={ref} className="team-slot-name">{text}</span>;
}

// The Mega Evolution symbol.
function MegaIcon() {
  return <img className="gimmick-icon" src={megaSymbol} alt="Mega Evolution" title="Mega Evolution" />;
}

// The Primal Reversion symbols: Omega (Primal Groudon) / Alpha (Primal Kyogre).
function PrimalIcon({ kind }: { kind: 'OMEGA' | 'ALPHA' }) {
  const omega = kind === 'OMEGA';
  const label = omega ? 'Primal Reversion (Omega)' : 'Primal Reversion (Alpha)';
  return <img className="gimmick-icon" src={omega ? omegaSymbol : alphaSymbol} alt={label} title={label} />;
}

// The Gigantamax / Dynamax symbol.
function GmaxIcon() {
  return <img className="gimmick-icon" src={dynamaxSymbol} alt="Gigantamax" title="Gigantamax" />;
}

// The item a fusion form is made with, shown in the (otherwise free) bottom-
// left corner. The base forms (base Kyurem / Necrozma) show their Key Item in
// the normal held-item corner instead; Ultra Necrozma keeps its held Z-Crystal
// there too, so it is not a fusion badge.
const FUSION_ITEM: Record<string, string> = {
  'kyurem-black': 'dna-splicers',
  'kyurem-white': 'dna-splicers',
  'necrozma-dawn': 'n-lunarizer',
  'necrozma-dusk': 'n-solarizer',
};

// The gender symbol for a filter-data `x` value ("both" / "none" -> none).
const GENDER: Record<string, string> = {
  male: '♂',
  female: '♀',
};

interface Props {
  members: TeamMember[];
  // Map a member name to its types (from the coverage response) for a badge.
  types?: Record<string, string[]>;
  // The pokemon filter data ({name: {x: gender, f: form kind, ...}}) for the
  // corner badges; when absent the badges are simply not drawn.
  filters?: Record<string, FilterEntry>;
  // The builder: clicking a slot opens the picker for it.
  onSlotClick?: (index: number) => void;
  // The builder: click the ✕ to clear a filled slot.
  onClear?: (index: number) => void;
  // Highlight the slot the picker is editing, so the target is obvious.
  activeIndex?: number;
  // Builder: true when a Pokémon isn't in the selected game; its slot is
  // greyed out and the ✕ turns red so the user removes it.
  unavailable?: (name: string) => boolean;
}

// A team as six slots. Each filled slot shows the Pokémon's sprite, name and
// type badges; an empty slot is a dashed placeholder (or a "+ Add" button in
// the builder). The same grid renders a team in the builder and a shared
// team read-only.
export function TeamSlotGrid({
  members,
  types = {},
  filters = {},
  onSlotClick,
  onClear,
  activeIndex,
  unavailable,
}: Props) {
  const interactive = Boolean(onSlotClick);
  // Always render six slots, padding with empty ones.
  const slots: (TeamMember | null)[] = Array.from({ length: 6 }, (_, i) =>
    members[i] || null,
  );

  return (
    <div className="team-grid">
      {slots.map((m, i) => {
        const filled = Boolean(m && m.name);
        const active = i === activeIndex;
        if (!filled) {
          return (
            <button
              key={i}
              type="button"
              className={'team-slot team-slot-empty' + (interactive ? '' : ' team-slot-static')}
              disabled={!interactive}
              onClick={() => onSlotClick && onSlotClick(i)}
            >
              <span className="team-slot-add" aria-hidden="true">＋</span>
              <span className="team-slot-name">Add Pokémon</span>
            </button>
          );
        }
        // The corner badges: gender (top-left), gimmick symbol (bottom-left),
        // the fusion's Key Item (bottom-left too, when there's no gimmick),
        // and the held item's icon (bottom-right).
        const f = filters[m!.name];
        // Locked species use their one sex; a two-gender species shows the
        // member's chosen gender (male until the editor's button changes it).
        const gx = f ? String(f.x || '') : '';
        const gender = gx === 'both'
          ? (m!.gender === 'female' ? '♀' : '♂')
          : GENDER[gx];
        const gimmick = m!.name === 'groudon-primal' ? 'OMEGA'
          : m!.name === 'kyogre-primal' ? 'ALPHA'
          : f ? GIMMICK[String(f.f || '')] : undefined;
        const fusion = FUSION_ITEM[m!.name];
        const item = m!.item;
        const out = Boolean(unavailable && unavailable(m!.name));
        return (
          <div
            key={i}
            className={'team-slot team-slot-filled' + (active ? ' team-slot-active' : '') + (out ? ' team-slot-unavailable' : '') + (interactive ? '' : ' team-slot-static')}
            onClick={interactive ? () => onSlotClick!(i) : undefined}
          >
            {gender && (
              <span
                className={
                  'team-slot-gender ' +
                  (gender === '♀' ? 'gender-female' : 'gender-male')
                }
                title="Gender"
                aria-hidden="true"
              >
                {gender}
              </span>
            )}
            {(gimmick || m!.tera_type) && (
              <span className="team-slot-gimmick">
                {gimmick === 'MEGA' && <MegaIcon />}
                {gimmick === 'GMAX' && <GmaxIcon />}
                {(gimmick === 'OMEGA' || gimmick === 'ALPHA') && <PrimalIcon kind={gimmick} />}
                {m!.tera_type && (teraIcon(m!.tera_type) ? (
                  <img
                    className="gimmick-icon tera-icon"
                    src={teraIcon(m!.tera_type)}
                    alt={'Tera ' + cap(m!.tera_type)}
                    title={'Tera ' + cap(m!.tera_type)}
                  />
                ) : (
                  // No downloaded crystal image: draw one in the type's colour.
                  <span
                    className={'gimmick-icon tera-icon tera-fallback type-' + m!.tera_type}
                    title={'Tera ' + cap(m!.tera_type)}
                  />
                ))}
              </span>
            )}
            {fusion && (
              <ItemIcon
                name={fusion}
                className="team-slot-item team-slot-fusion"
                title={cap(fusion) + ' (fusion)'}
              />
            )}
            {item && (
              <ItemIcon
                name={item}
                className="team-slot-item"
                title={cap(item)}
              />
            )}
            {interactive && (
              <button
                type="button"
                className={'team-slot-remove' + (out ? ' team-slot-remove-warn' : '')}
                aria-label={'Remove ' + cap(m!.name)}
                title={out ? 'Not in this game — remove it' : undefined}
                onClick={(e) => {
                  e.stopPropagation();
                  onClear && onClear(i);
                }}
              >
                ✕
              </button>
            )}
            {/* Shiny members show the shiny 3D HOME render when one exists;
                if that file is missing it falls back to the normal sprite. */}
            {(() => {
              const src = m!.shiny ? (m!.sprite_shiny || m!.sprite) : m!.sprite;
              return src ? (
                <span className="team-slot-sprite" data-name={pokemonDisplayName(m!.name)}>
                <img
                  key={src}
                  src={getTrim(src) || src}
                  className={'team-slot-img' + (m!.shiny && m!.sprite_shiny ? ' shiny' : '')}
                  alt={cap(m!.name)}
                  decoding="sync"
                  crossOrigin="anonymous"
                  onLoad={(e) => trimSprite(e.currentTarget, src)}
                  onError={(e) => {
                    // The shiny render is missing for this form — use the
                    // normal one. Guarded so it never loops.
                    if (src !== m!.sprite && !e.currentTarget.dataset.fellBack) {
                      e.currentTarget.dataset.fellBack = '1';
                      e.currentTarget.src = m!.sprite!;
                    }
                  }}
                />
                </span>
              ) : (
                <span className="team-slot-placeholder" aria-hidden="true">{pokemonDisplayName(m!.name)}</span>
              );
            })()}
            <FitName text={m!.nickname || pokemonDisplayName(m!.name)} />
            {types[m!.name] && types[m!.name].length > 0 && (
              <TypeBadges types={types[m!.name]} />
            )}
          </div>
        );
      })}
    </div>
  );
}
