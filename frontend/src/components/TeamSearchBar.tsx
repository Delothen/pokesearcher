import { useState } from 'react';

export interface TeamFilterField {
  id: string;
  label: string;
  value: string;
  anyLabel?: string;               // text of the "no filter" option; omit for no blank option
  options: { value: string; label: string }[];
  onChange: (v: string) => void;
}

// The search row used on My Teams and Community Teams: a Filters button, the
// search box and a Search button. Filters opens the same full-width panel
// (above the row) that the other tabs use. It reuses the site's existing
// .search-form / .filter-* styles.
export function TeamSearchBar({
  value,
  onChange,
  placeholder,
  fields,
  activeCount,
  onClear,
}: {
  value: string;
  onChange: (v: string) => void;
  placeholder: string;
  fields: TeamFilterField[];
  activeCount: number;
  onClear: () => void;
}) {
  const [open, setOpen] = useState(false);
  return (
    <div className="search-wrapper team-search-wrapper">
      <form
        className="search-form"
        onSubmit={(e) => {
          e.preventDefault();
          (document.activeElement as HTMLElement | null)?.blur();
        }}
      >
        <div className="filter-panel-wrap" hidden={!open}>
          <div className="filter-panel">
            <div className="filter-grid">
              {fields.map((f) => (
                <label className="filter-field" key={f.id}>
                  <span className="filter-label">{f.label}</span>
                  <select value={f.value} onChange={(e) => f.onChange(e.target.value)}>
                    {f.anyLabel !== undefined && <option value="">{f.anyLabel}</option>}
                    {f.options.map((o) => (
                      <option key={o.value} value={o.value}>{o.label}</option>
                    ))}
                  </select>
                </label>
              ))}
              {activeCount > 0 && (
                <div className="filter-clear-cell">
                  <button type="button" className="filter-clear" onClick={onClear}>
                    Clear filters
                  </button>
                </div>
              )}
            </div>
          </div>
        </div>
        <button
          className={'filter-toggle' + (activeCount ? ' has-filters' : '')}
          type="button"
          aria-expanded={open ? 'true' : 'false'}
          onClick={() => setOpen(!open)}
        >
          <svg className="filter-icon" width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
            <path d="M3 5h18l-7 8v6l-4 2v-8z" />
          </svg>
          <span className="filter-toggle-text">Filters{activeCount ? ` (${activeCount})` : ''}</span>
        </button>
        <input
          type="text"
          value={value}
          onChange={(e) => onChange(e.target.value)}
          placeholder={placeholder}
          autoComplete="off"
          aria-label={placeholder}
        />
        <button type="submit" className="search-submit">Search</button>
      </form>
    </div>
  );
}
