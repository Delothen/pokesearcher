import {
  useCallback, useEffect, useRef, useState,
} from 'react';
import { pksScore } from '../lib/suggest';
import { slugLabel, type SlugKind } from '../lib/slugLabel';
import { FilterBar } from './FilterBar';
import type { Chosen, Field } from '../lib/filters';
import { TypeBadge } from './TypeBadge';
import { ItemIcon } from './ItemIcon';
import { BoxSpacer, useVirtualRows } from '../lib/useVirtualRows';

export interface SugItem {
  name: string;
  sprite?: string;
}

interface Props {
  items: (string | SugItem)[];
  kind: string;
  placeholder?: string;
  initialValue?: string;
  onSearch: (name: string) => void;
  /** Called when the field is emptied (e.g. to remove a held item). */
  onClear?: () => void;
  /** Build a suggestion icon URL from a name (items). Omit for text-only. */
  iconFor?: (name: string) => string | undefined;
  /**
   * Build a suggestion's leading type badge from a name (moves). When this is
   * provided and returns a type, a coloured type badge is drawn in the left
   * slot instead of an icon.
   */
  typeFor?: (name: string) => string | undefined;
  /**
   * Skip the filter bar above the input (natures have no filter data, so the
   * bar would only show "Filters are unavailable").
   */
  noFilter?: boolean;
  /** A one-line description shown under each suggestion's name (items). */
  descFor?: (name: string) => string | undefined;
  /** Filters switched on when the bar loads (e.g. { game: 'scarlet-violet' }). */
  filterDefaults?: Chosen;
  /** Override which filter fields the bar shows (keep the array stable). */
  filterFields?: Field[];
}

const norm = (s: string) =>
  s.toLowerCase().replace(/[\s_]+/g, '-').replace(/[^a-z0-9-]/g, '');

// A search box with a live, typo-tolerant suggestion dropdown and a filter bar
// above it. Used by the Moves / Abilities / Items pages (the Pokémon search
// has its own, richer SearchBox). `iconFor` draws a sprite beside each name.
export function NameSearchBox({
  items,
  kind,
  placeholder = 'Type a name…',
  initialValue = '',
  onSearch,
  onClear,
  iconFor,
  typeFor,
  noFilter,
  descFor,
  filterDefaults,
  filterFields,
}: Props) {
  const [value, setValue] = useState(() =>
    initialValue ? slugLabel(initialValue, kind as SlugKind) : '',
  );
  // The raw slug the current value refers to, when it came from a picked
  // suggestion (or the URL). Submitting uses this, not the pretty text.
  const [picked, setPicked] = useState<string | null>(
    () => (initialValue ? initialValue : null),
  );
  const [matches, setMatches] = useState<SugItem[]>([]);
  const [show, setShow] = useState(false);
  const [active, setActive] = useState(-1);
  const [filtered, setFiltered] = useState<(string | SugItem)[]>(items);
  const boxRef = useRef<HTMLDivElement>(null);
  // Bumped when the browser tab regains focus / visibility so the suggestion
  // list is rebuilt (it could be left empty after a tab switch).
  const [viewTick, setViewTick] = useState(0);

  const nameOf = (i: string | SugItem) =>
    typeof i === 'string' ? i : i.name;
  const iconOf = (i: string | SugItem): string | undefined =>
    typeof i === 'string' ? undefined : i.sprite;

  const render = useCallback(
    (q: string, pool: (string | SugItem)[]) => {
      // dedupe by normalized name (a form and its base can share a spelling).
      // Show every match — the dropdown scrolls, so all results stay reachable
      // (the Pokémon SearchBox already does this).
      const seen: Record<string, boolean> = {};
      const out: SugItem[] = [];
      // Empty query (the field was just clicked, nothing typed): show the whole
      // pool, not a score-filtered subset — pksScore only matches a partial list
      // when the query is empty, which would hide most entries.
      const items = q
        ? pool
            .map((p) => ({ p, s: pksScore(nameOf(p), q) }))
            .filter((x) => x.s > 0)
            .sort((a, b) => b.s - a.s)
            .map((x) => x.p)
        : pool;
      for (const p of items) {
        const n = norm(nameOf(p));
        if (seen[n]) continue;
        seen[n] = true;
        out.push(typeof p === 'string' ? { name: p } : p);
      }
      setMatches(out);
    },
    [],
  );

  // Keep the field in sync with the URL when a new search is made, so the box
  // always reflects the term currently being looked up — in the display
  // naming (e.g. "Acid Downpour (Physical)" not "acid-downpour--physical").
  useEffect(() => {
    setValue(initialValue ? slugLabel(initialValue, kind as SlugKind) : '');
    setPicked(initialValue || null);
    // `kind` is constant for a given box, so it need not be a dependency.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [initialValue]);

  // With no filter bar (noFilter) nothing else drives `filtered`, and the
  // items list is loaded async — re-sync the pool whenever the list arrives.
  // There is no user-applied filter in this mode, so this never clobbers one.
  useEffect(() => {
    if (noFilter) setFiltered(items);
  }, [items, noFilter]);

  useEffect(() => {
    render(value.trim(), filtered);
  }, [filtered, value, render, viewTick]);

  // Coming back to the tab (or re-focusing the window) re-runs the suggestion
  // filter, and restores the full pool if it was somehow left empty.
  useEffect(() => {
    const refresh = () => {
      if (document.visibilityState !== 'visible') return;
      setFiltered((f) => (f.length === 0 ? items : f));
      setViewTick((t) => t + 1);
    };
    document.addEventListener('visibilitychange', refresh);
    window.addEventListener('focus', refresh);
    return () => {
      document.removeEventListener('visibilitychange', refresh);
      window.removeEventListener('focus', refresh);
    };
  }, [items]);

  useEffect(() => {
    const onDoc = (e: MouseEvent) => {
      if (boxRef.current && !boxRef.current.contains(e.target as Node)) {
        setShow(false);
      }
    };
    document.addEventListener('click', onDoc);
    return () => document.removeEventListener('click', onDoc);
  }, []);

  const choose = (name: string) => {
    // Show the display naming in the field; remember the raw slug so the
    // submit and navigation use the real name, not the pretty text.
    setValue(slugLabel(name, kind as SlugKind));
    setPicked(name);
    setShow(false);
    setActive(-1);
    onSearch(name);
  };

  // Only the suggestions near the visible part of the dropdown are rendered.
  const vr = useVirtualRows<HTMLDivElement>({
    count: matches.length, estimate: 53, overscan: 8, minCount: 40,
  });

  // Keep the keyboard-selected suggestion in view (it may not be rendered).
  useEffect(() => {
    const box = vr.ref.current?.parentElement;
    if (!box || active < 0) return;
    const top = active * vr.rowHeight;
    if (top < box.scrollTop) box.scrollTop = top;
    else if (top + vr.rowHeight > box.scrollTop + box.clientHeight) {
      box.scrollTop = top + vr.rowHeight - box.clientHeight;
    }
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [active]);

  const onKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === 'ArrowDown') {
      e.preventDefault();
      setShow(true);
      setActive((i) => (matches.length ? (i + 1) % matches.length : -1));
    } else if (e.key === 'ArrowUp') {
      e.preventDefault();
      setActive((i) =>
        matches.length ? (i - 1 + matches.length) % matches.length : -1);
    } else if (e.key === 'Enter') {
      if (active >= 0 && matches[active]) {
        e.preventDefault();
        choose(matches[active].name);
      }
    } else if (e.key === 'Escape') {
      setShow(false);
    }
  };

  return (
    <div className="search-wrapper" ref={boxRef}>
      <form
        className="search-form"
        onSubmit={(e) => {
          e.preventDefault();
          if (value.trim()) {
            setShow(false);
            // Submit the raw slug when the value came from a picked
            // suggestion; fall back to the typed text for a hand-typed
            // search.
            onSearch(picked ?? value.trim());
          }
        }}
      >
        {!noFilter && (
          <FilterBar
            kind={kind}
            items={items}
            onChange={setFiltered}
            defaults={filterDefaults}
            fields={filterFields}
          />
        )}
        <input
          type="text"
          value={value}
          placeholder={placeholder}
          autoComplete="off"
          required
          onChange={(e) => {
            setValue(e.target.value);
            setPicked(null); // the user is typing a fresh value
            if (!e.target.value.trim()) onClear?.();
            setShow(true);
            setActive(-1);
          }}
          onMouseDown={() => {
            if (filtered.length) setShow(true);
          }}
          onFocus={() => {
            // Open on focus (a click fires focus) whenever there is anything
            // to show, so the dropdown is reliable even when the field
            // already holds a value.
            if (filtered.length) setShow(true);
          }}
          onKeyDown={onKeyDown}
        />
        <button type="submit" className="search-submit">Search</button>
      </form>
      <div
        className="suggestions"
        style={{ display: show ? 'block' : 'none' }}
      >
        {matches.length === 0 ? (
          <div className="suggestion-empty">No matches.</div>
        ) : (
          <div ref={vr.ref}>
          <BoxSpacer height={vr.padTop} />
          {matches.slice(vr.first, vr.last).map((p, k) => {
            const i = vr.first + k;
            return (
            <div
              key={p.name}
              data-vrow
              className={
                'suggestion-item' +
                (i === active ? ' suggestion-active' : '')
              }
              onMouseDown={(e) => {
                e.preventDefault();
                choose(p.name);
              }}
            >
              {typeFor ? (
                // Moves: a coloured type badge in the left slot.
                <span className="suggestion-type">
                  {(() => {
                    const t = typeFor(p.name);
                    return t ? <TypeBadge type={t} /> : null;
                  })()}
                </span>
              ) : kind === 'item' ? (
                <ItemIcon name={p.name} className="suggestion-item-icon" alt="" />
              ) : (
                (iconFor
                  ? iconFor(p.name)
                  : iconOf(p)) && (
                  <img
                    src={iconFor ? iconFor(p.name) : iconOf(p)}
                    alt=""
                    loading="lazy"
                    decoding="sync"
                    onError={(e) => {
                      const img = e.currentTarget;
                      // items: the art is sometimes filed as --held
                      if (iconFor && !img.dataset.held) {
                        img.dataset.held = '1';
                        const alt = iconFor(p.name);
                        if (alt && alt.indexOf('--held') === -1) {
                          img.src = alt.replace('.png', '--held.png');
                          return;
                        }
                      }
                      img.style.visibility = 'hidden';
                    }}
                  />
                )
              )}
              {descFor ? (
                <div className="suggestion-text">
                  <span className="suggestion-name">
                    {slugLabel(p.name, kind as 'pokemon' | 'move' | 'ability' | 'item')}
                  </span>
                  {descFor(p.name) && (
                    <span className="suggestion-desc">{descFor(p.name)}</span>
                  )}
                </div>
              ) : (
                <span>{slugLabel(p.name, kind as 'pokemon' | 'move' | 'ability' | 'item')}</span>
              )}
            </div>
            );
          })}
          <BoxSpacer height={vr.padBottom} />
          </div>
        )}
      </div>
    </div>
  );
}
