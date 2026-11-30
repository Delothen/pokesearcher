import { useEffect, useLayoutEffect, useRef, useState, type RefObject } from 'react';

// Windowing ("virtual scrolling") for long lists and tables: only the rows on
// screen plus `overscan` rows above and below are rendered; the rest are
// replaced by two spacers so the scroll height stays right.
//
// Works whether the page (window) or a nearby scrolling box does the
// scrolling. Rows are assumed to be about the same height: the real height is
// measured from the rendered rows, so `estimate` only matters for the first
// paint. Put `data-vrow` on every real row so it can be measured.

interface Opts {
  count: number;
  estimate?: number; // first-guess row height in px
  overscan?: number; // extra rows rendered above and below the view
  minCount?: number; // at or below this many rows, render everything
}

interface Win { first: number; last: number; h: number }

function scrollParent(el: HTMLElement): HTMLElement | null {
  for (let p = el.parentElement; p; p = p.parentElement) {
    const oy = getComputedStyle(p).overflowY;
    if ((oy === 'auto' || oy === 'scroll') && p.scrollHeight > p.clientHeight + 1) return p;
  }
  return null;
}

export function useVirtualRows<T extends HTMLElement>({
  count, estimate = 44, overscan = 10, minCount = 60,
}: Opts) {
  const ref = useRef<T | null>(null);
  const [win, setWin] = useState<Win>({
    first: 0, last: Math.min(count, minCount), h: estimate,
  });
  const latest = useRef<() => void>(() => {});

  latest.current = () => {
    if (count <= minCount) {
      if (win.first !== 0 || win.last !== count) setWin({ first: 0, last: count, h: win.h });
      return;
    }
    const el = ref.current;
    if (!el) return;

    // Measure the real row height from the rendered rows.
    let h = win.h;
    const rows = el.querySelectorAll<HTMLElement>('[data-vrow]');
    if (rows.length >= 3) {
      const span = rows[rows.length - 1].getBoundingClientRect().bottom
        - rows[0].getBoundingClientRect().top;
      const avg = span / rows.length;
      if (avg > 4 && Math.abs(avg - h) > 1) h = avg;
    }

    // The visible slice of the list, in px from the list's top.
    const rect = el.getBoundingClientRect();
    let vTop = 0;
    let vBottom = window.innerHeight;
    const sp = scrollParent(el);
    if (sp) {
      const r = sp.getBoundingClientRect();
      vTop = Math.max(vTop, r.top);
      vBottom = Math.min(vBottom, r.bottom);
    }
    const relTop = vTop - rect.top;
    const relBottom = vBottom - rect.top;

    let first = Math.floor(relTop / h) - overscan;
    let last = Math.ceil(relBottom / h) + overscan;
    first = Math.max(0, Math.min(first, count - overscan));
    last = Math.min(count, Math.max(last, first + overscan));

    if (first !== win.first || last !== win.last || h !== win.h) {
      setWin({ first, last, h });
    }
  };

  // After every render (the list or its filter may have changed).
  useLayoutEffect(() => { latest.current(); });

  // On any scroll (window or an inner box: capture catches both) and resize.
  useEffect(() => {
    let raf = 0;
    const run = () => {
      if (raf) return;
      raf = requestAnimationFrame(() => { raf = 0; latest.current(); });
    };
    window.addEventListener('scroll', run, { capture: true, passive: true });
    window.addEventListener('resize', run);
    return () => {
      window.removeEventListener('scroll', run, true);
      window.removeEventListener('resize', run);
      if (raf) cancelAnimationFrame(raf);
    };
  }, []);

  const virtual = count > minCount;
  const first = virtual ? Math.min(win.first, count) : 0;
  const last = virtual ? Math.min(win.last, count) : count;
  return {
    ref: ref as RefObject<T | null>,
    first,
    last,
    rowHeight: win.h,
    padTop: first * win.h,
    padBottom: (count - last) * win.h,
  };
}

// Spacer rows for a <tbody>.
export function RowSpacer({ height, cols }: { height: number; cols: number }) {
  if (height <= 0) return null;
  return (
    <tr aria-hidden="true" className="vspacer" style={{ height }}>
      <td colSpan={cols} style={{ padding: 0, border: 0, height }} />
    </tr>
  );
}

// Spacer for a plain <div> list.
export function BoxSpacer({ height }: { height: number }) {
  return height > 0 ? <div aria-hidden="true" style={{ height }} /> : null;
}
