import {
  forwardRef, useCallback, useEffect, useImperativeHandle, useRef, useState,
} from 'react';
import type { PokemonEntry } from '../api/client';
import { pksScore } from '../lib/suggest';
import { slugLabel } from '../lib/slugLabel';
import { spriteChain } from '../lib/shared';
import { FilterBar } from './FilterBar';
import { BoxSpacer, useVirtualRows } from '../lib/useVirtualRows';

export interface SearchBoxHandle {
  el: HTMLInputElement | null;
  // Focus the field and open its suggestion list, and keep it open even though
  // the click that triggered this originated outside the box (the slot's
  // "Add Pokémon" button) — which the normal click-outside handler would close.
  open: () => void;
}

interface Props {
  list: PokemonEntry[];
  placeholder?: string;
  initialValue?: string;
  onSearch: (name: string) => void;
  // Empty the field after a pick / submit (the Team Builder's add bar): the
  // picked name would otherwise stay in the field, and once that species is
  // on the team it is no longer in the list, so the dropdown said "No matches".
  clearAfterPick?: boolean;
}

// Arceus, Silvally and Unown are listed twice: the plain name and the typed form
// ("(Normal)" / "(A)").
// Only the typed form is suggested (the plain one is a duplicate of it).
const HIDDEN_SUGGESTIONS = new Set(['arceus', 'silvally', 'unown']);

// The search box with a live, typo-tolerant suggestion dropdown and a filter
// bar beside it (ported from the original site's home page). The dropdown
// reopens whenever the field is clicked (not just typed in), so it works even
// when the field already holds a value.
export const SearchBox = forwardRef<SearchBoxHandle, Props>(
  function SearchBox(
    { list, placeholder = 'Type a name…', initialValue = '', onSearch, clearAfterPick = false },
    ref,
  ) {
    const [value, setValue] = useState(() =>
      initialValue ? slugLabel(initialValue, 'pokemon') : '',
    );
    // The raw slug the current value refers to, when it came from a picked
    // suggestion (or the URL). Submitting uses this, not the pretty text.
    const [picked, setPicked] = useState<string | null>(() =>
      initialValue ? initialValue : null,
    );
    const [matches, setMatches] = useState<PokemonEntry[]>([]);
    const [show, setShow] = useState(false);
    const [active, setActive] = useState(-1);
    const [filtered, setFiltered] = useState<PokemonEntry[]>(list);
    const boxRef = useRef<HTMLDivElement>(null);
    const inputRef = useRef<HTMLInputElement>(null);
    // When open() was just called (e.g. the slot's "Add Pokémon" button), the
    // triggering click lands outside the box; without this the click-outside
    // handler would close the dropdown the very moment it opened.
    const suppressClose = useRef(false);
    // Bumped by open() so the suggestion list is rebuilt even when the value
    // was already empty (setValue('') alone would not re-run the effect).
    const [openTick, setOpenTick] = useState(0);

    // Expose the input so the owning page can focus / clear it. The getter
    // reads inputRef.current on demand — the empty dep array would otherwise
    // pin `el` to the (null) value from mount.
    useImperativeHandle(
      ref,
      () => ({
        get el() { return inputRef.current; },
        open() {
          // Clear a stale name left over from a previous selection so it
          // doesn't pre-fill the new "add Pokémon" step (§29).
          setValue('');
          setPicked(null);
          setShow(true);
          setOpenTick((t) => t + 1);
          suppressClose.current = true;
          inputRef.current?.focus();
        },
      }),
      [],
    );

    const render = useCallback(
      (q: string, pool: PokemonEntry[]) => {
        pool = pool.filter((p) => !HIDDEN_SUGGESTIONS.has(p.name));
        if (!q) {
          // Empty query: show the whole list — the dropdown scrolls, so every
          // result is reachable, not just the first page.
          setMatches(pool);
          return;
        }
        const scored = pool
          .map((p) => ({ p, s: pksScore(p.name, q) }))
          .filter((x) => x.s > 0)
          .sort((a, b) => b.s - a.s);
        setMatches(scored.map((x) => x.p));
      },
      [],
    );

    // Keep the field in sync with the URL when a new search is made (e.g. a
    // suggestion is picked, or the user lands on /search?q=…): the box should
    // always show the term that's currently being looked up, in the display
    // naming (e.g. "Tatsugiri (Curly)" not "tatsugiri-curly").
    useEffect(() => {
      setValue(initialValue ? slugLabel(initialValue, 'pokemon') : '');
      setPicked(initialValue || null);
    }, [initialValue]);

    // Coming back to the browser tab (or re-focusing the window) rebuilds the
    // suggestion list, and restores the full pool if it was left empty.
    useEffect(() => {
      const refresh = () => {
        if (document.visibilityState !== 'visible') return;
        setFiltered((f) => (f.length === 0 ? list : f));
        setOpenTick((t) => t + 1);
      };
      document.addEventListener('visibilitychange', refresh);
      window.addEventListener('focus', refresh);
      return () => {
        document.removeEventListener('visibilitychange', refresh);
        window.removeEventListener('focus', refresh);
      };
    }, [list]);

    // Defensive re-sync: the Pokémon list loads async, so pick it up when it
    // arrives (with no filter applied the FilterBar already emits the same
    // list, so this is a no-op in that case).
    useEffect(() => {
      setFiltered(list);
    }, [list]);

    // Re-run the suggestion filter when the filter bar's selection changes.
    useEffect(() => {
      render(value.trim(), filtered);
    }, [filtered, value, render, openTick]);

    // Close on a click outside the box (the input re-opens it on mousedown,
    // which fires before this, so clicking the field never closes it). A click
    // that just called open() is ignored, so the dropdown stays open.
    useEffect(() => {
      const onDoc = (e: MouseEvent) => {
        if (boxRef.current && !boxRef.current.contains(e.target as Node)) {
          if (suppressClose.current) {
            suppressClose.current = false;
            return;
          }
          setShow(false);
        }
      };
      document.addEventListener('click', onDoc);
      return () => document.removeEventListener('click', onDoc);
    }, []);

    const choose = (name: string) => {
      // Show the display naming in the field; remember the raw slug so the
      // submit and navigation use the real name, not the pretty text.
      setValue(clearAfterPick ? '' : slugLabel(name, 'pokemon'));
      setPicked(clearAfterPick ? null : name);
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
          matches.length ? i - 1 + (matches.length + i) % matches.length : -1);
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
              // suggestion (the pretty text isn't a valid name); fall back
              // to the typed text for a hand-typed search.
              onSearch(picked ?? value.trim());
              if (clearAfterPick) {
                setValue('');
                setPicked(null);
              }
            }
          }}
        >
          <FilterBar
            kind="pokemon"
            items={list}
            onChange={(f, userInitiated) => {
              setFiltered(f);
              // Picking a filter opens the suggestion list.
              if (userInitiated) setShow(true);
            }}
          />
          <input
            ref={inputRef}
            type="text"
            value={value}
            placeholder={placeholder}
            autoComplete="off"
            required
            onChange={(e) => {
              setValue(e.target.value);
              setPicked(null); // the user is typing a fresh value
              setShow(true);
              setActive(-1);
            }}
            onMouseDown={() => {
              // Re-open the list on every click, including a re-focus of a
              // field that already has text.
              if (filtered.length) setShow(true);
            }}
            onFocus={() => {
              // Open on focus too (a click fires focus), whenever there is
              // anything to show — this is what makes the dropdown reliable,
              // including on a field that already holds a value.
              if (filtered.length) setShow(true);
            }}
            onKeyDown={onKeyDown}
          />
          <button type="submit" className="search-submit">Search</button>
        </form>
        <div className="suggestions" style={{ display: show ? 'block' : 'none' }}>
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
                <img
                  src={p.sprite_sm || p.sprite}
                  alt=""
                  loading="lazy"
                  decoding="sync"
                  className={p.sprite_sm ? 'sprite-pixel' : p.sprite_3d ? 'sprite-3d' : ''}
                  onError={(e) =>
                    spriteChain(e.currentTarget, p.sprite_sm ? p.sprite_sm_alt : p.sprite_alt)}
                />
                <span>{slugLabel(p.name, 'pokemon')}</span>
              </div>
              );
            })}
            <BoxSpacer height={vr.padBottom} />
            </div>
          )}
        </div>
      </div>
    );
  },
);
