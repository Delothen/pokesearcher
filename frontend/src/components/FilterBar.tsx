import { useEffect, useMemo, useRef, useState } from 'react';
import { api, type FilterEntry } from '../api/client';
import { pageMemory } from '../lib/shared';
import {
  applyFilters, fieldsFor, fieldCount, type Chosen, type Field,
} from '../lib/filters';

interface Props<T extends { name: string } | string> {
  kind: string;
  items: T[];
  onChange: (filtered: T[], userInitiated?: boolean) => void;
  /**
   * Override which fields the bar shows (e.g. the member-editor's moves
   * filter shows only Type + Category, not the full moves set). Defaults to
   * `fieldsFor(kind)`.
   */
  fields?: Field[];
  /**
   * Filters switched on when the bar first loads (e.g. the item search starts
   * on the selected game). A default no searchable item matches is dropped.
   */
  defaults?: Chosen;
}

// A filter bar (Type, Generation, ...) that narrows the suggestions. The data
// comes from /api/filter-data/?kind=... ; the bar is hidden until it loads.
// filter-data is the same for a given kind no matter which page it's on, so
// cache it per kind. A component that remounts (e.g. a tab switch) then
// re-renders immediately with its data instead of flashing
// "Filters are unavailable" while it re-fetches.
const filterCache: Record<string, Record<string, FilterEntry> | null> = {};

export function FilterBar<T extends { name: string } | string>({
  kind,
  items,
  onChange,
  fields: fieldsProp,
  defaults,
}: Props<T>) {
  const [data, setData] = useState<Record<string, FilterEntry> | null>(
    () => filterCache[kind] ?? null,
  );
  const [chosen, setChosen] = useState<Chosen>({});
  const [open, setOpen] = useState(false);

  const fields = useMemo(
    () => fieldsProp ?? fieldsFor(kind),
    [kind, fieldsProp],
  );

  useEffect(() => {
    // Serve from the cache when we already have this kind's data.
    if (filterCache[kind]) {
      setData(filterCache[kind]!);
      return;
    }
    let cancelled = false;
    api
      .filterData(kind)
      .then((d) => {
        if (cancelled) return;
        const clean = d || {};
        filterCache[kind] = clean;
        setData(clean);
      })
      .catch(() => {
        if (cancelled) return;
        // Remember the failure too, so a remount doesn't re-fetch and flash.
        filterCache[kind] = {};
        setData({});
      });
    return () => {
      cancelled = true;
    };
  }, [kind]);

  // Re-apply whenever the filters, the data, or the item list change (the
  // list is async, so it can arrive after this component mounts).
  // Callers often pass a fresh array every render (items.map(...)), which
  // would re-fire this effect, call onChange -> setState -> re-render ->
  // a fresh array again: an endless render loop that starves the router.
  // So key the effect on the item NAMES, and read the latest items/onChange
  // from refs.
  const itemsRef = useRef(items);
  const onChangeRef = useRef(onChange);
  itemsRef.current = items;
  onChangeRef.current = onChange;
  const itemsKey = items
    .map((i) => (typeof i === 'string' ? i : i.name))
    .join('\n');
  // Apply the default filters once, when both the filter data and the list of
  // names are there, keeping only those that still match something.
  const defaultsRef = useRef(defaults);
  // The defaults the user switched off by clearing the filters are
  // remembered for the session, so a refresh does not bring them back.
  const initialDefaults = useRef(defaults);
  const offKey = 'filters-off-' + kind;
  useEffect(() => {
    const want = defaultsRef.current;
    if (!want || !data || !itemsRef.current.length) return;
    defaultsRef.current = undefined;
    if (pageMemory.get(offKey) === JSON.stringify(want)) return;
    const keep: Chosen = {};
    for (const f of fields) {
      const v = want[f.id];
      if (!v || Array.isArray(v)) continue;
      const ok = itemsRef.current.some((i) => {
        const entry = data[typeof i === 'string' ? i : i.name];
        return !!entry && f.test(entry, v);
      });
      if (ok) keep[f.id] = v;
    }
    if (Object.keys(keep).length) setChosen(keep);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data, itemsKey]);
  // True when the change came from the user touching a filter (not from the
  // data / list loading), so the search box can open its suggestions.
  const userRef = useRef(false);
  useEffect(() => {
    if (data === null) return;
    const user = userRef.current;
    userRef.current = false;
    const want = initialDefaults.current;
    if (user && want) {
      const on = Object.keys(want).some((k) => chosen[k]);
      pageMemory.set(offKey, on ? '' : JSON.stringify(want));
    }
    onChangeRef.current(applyFilters(itemsRef.current, data, fields, chosen), user);
    // `fields` is stable per mount (a useMemo of `kind`).
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data, chosen, itemsKey]);

  const setOption = (field: Field, value: string | string[]) => {
    userRef.current = true;
    setChosen((prev) => {
      const next = { ...prev };
      if (value === '' || (Array.isArray(value) && value.length === 0)) {
        delete next[field.id];
      } else {
        next[field.id] = value;
      }
      return next;
    });
  };

  // Render a fragment, not a wrapper: the toggle sits inline on the search
  // row (it is dropped straight into the .search-form flex row) and the panel
  // is a full-width, in-flow card that opens ABOVE the row (it pushes the row
  // down) — the same layout as the original site's filters. The panel wrapper
  // comes first in the DOM so it lands on the row above the button + input.
  const hasData = !!data && Object.keys(data).length > 0;
  // The dropdown options come only from what can actually be searched here:
  // a category / type / generation nothing in this list belongs to (Picnic
  // items in the item search, ...) would only ever show no results.
  const optionData = useMemo(() => {
    if (!data) return null;
    if (!itemsRef.current.length) return data;
    const out: Record<string, FilterEntry> = {};
    for (const i of itemsRef.current) {
      const n = typeof i === 'string' ? i : i.name;
      if (data[n]) out[n] = data[n];
    }
    return Object.keys(out).length ? out : data;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data, itemsKey]);
  const visibleFields = (optionData
    ? fields.filter((f) => (f.options(optionData) || []).length > 0)
    : []
  );
  const count = fieldCount(chosen);

  return (
    <>
      <div
        className="filter-panel-wrap"
        hidden={!open || (!hasData && visibleFields.length === 0)}
      >
        <div className="filter-panel">
          <div className="filter-summary">
            {hasData ? '' : 'Filters are unavailable right now.'}
          </div>
          {hasData && visibleFields.length > 0 && (
            <div className="filter-grid">
              {visibleFields.map((f) =>
                f.multi ? (
                  <MultiSelect
                    key={f.id}
                    field={f}
                    options={f.options(optionData!)!}
                    value={(chosen[f.id] as string[]) || []}
                    onChange={(v) => setOption(f, v)}
                  />
                ) : f.button ? (
                  // A single toggle (on/off) button, not a dropdown — the
                  // natures "Neutral" filter. Off = the filter is not active.
                  <label className="filter-field" key={f.id}>
                    <span className="filter-label">{f.label}</span>
                    <button
                      type="button"
                      className={
                        'filter-toggle filter-toggle-btn' +
                        (chosen[f.id] ? ' has-filters' : '')
                      }
                      aria-pressed={!!chosen[f.id]}
                      onClick={() => setOption(f, chosen[f.id] ? '' : 'on')}
                    >
                      {f.label}
                    </button>
                  </label>
                ) : (
                  <label className="filter-field" key={f.id}>
                    <span className="filter-label">{f.label}</span>
                    <select
                      value={(chosen[f.id] as string) || ''}
                      onChange={(e) => setOption(f, e.target.value)}
                    >
                      <option value="">Any</option>
                      {f.options(optionData!)!.map(([val, label]) => (
                        <option key={val} value={val}>
                          {label}
                        </option>
                      ))}
                    </select>
                  </label>
                ),
              )}
              {count > 0 && (
                <div className="filter-clear-cell">
                  <button
                    type="button"
                    className="filter-clear"
                    onClick={() => { userRef.current = true; setChosen({}); }}
                  >
                    Clear filters
                  </button>
                </div>
              )}
            </div>
          )}
        </div>
      </div>
      <button
        className={'filter-toggle' + (count ? ' has-filters' : '')}
        type="button"
        aria-expanded={open ? 'true' : 'false'}
        onClick={() => setOpen(!open)}
      >
        <svg className="filter-icon" width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
          <path d="M3 5h18l-7 8v6l-4 2v-8z" />
        </svg>
        <span className="filter-toggle-text">Filters{count ? ` (${count})` : ''}</span>
        {count > 0 && <span className="filter-count">{count}</span>}
      </button>
    </>
  );
}

function MultiSelect({
  field,
  options,
  value,
  onChange,
}: {
  field: Field;
  options: [string, string][];
  value: string[];
  onChange: (v: string[]) => void;
}) {
  const [open, setOpen] = useState(false);
  const max = field.max || 2;
  const labels: Record<string, string> = {};
  for (const [v, l] of options) labels[v] = l;
  const summary = value.length
    ? value.map((v) => labels[v]).join(' + ')
    : 'Any';

  return (
    <div className="filter-field filter-multi">
      <span className="filter-label">{field.label} (up to {max})</span>
      <button
        type="button"
        className="multi-btn"
        aria-haspopup="true"
        aria-expanded={open ? 'true' : 'false'}
        onClick={() => setOpen(!open)}
      >
        {summary}
      </button>
      <div className="multi-list" hidden={!open}>
        {options.map(([val, label]) => {
          const checked = value.includes(val);
          const disabled = !checked && value.length >= max;
          return (
            <label
              key={val}
              className={'multi-opt' + (disabled ? ' disabled' : '')}
            >
              <input
                type="checkbox"
                checked={checked}
                disabled={disabled}
                onChange={(e) => {
                  const next = e.target.checked
                    ? [...value, val]
                    : value.filter((x) => x !== val);
                  onChange(next);
                }}
              />
              <span>{label}</span>
            </label>
          );
        })}
      </div>
    </div>
  );
}
