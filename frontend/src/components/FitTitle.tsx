import { useLayoutEffect, useRef, type ReactNode } from 'react';

// An <h2> that stays on one line: if the text is too wide for its box, the
// font shrinks (down to 40% of normal) until it fits. `text` is only used to
// refit when the content changes.
export function FitTitle({ text, children }: { text: string; children: ReactNode }) {
  const ref = useRef<HTMLHeadingElement | null>(null);

  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    const fit = () => {
      const base = parseFloat(getComputedStyle(el).fontSize);
      el.style.fontSize = '';
      let size = base;
      while (el.scrollWidth > el.clientWidth + 1 && size > 0.4 * base) {
        size -= 1;
        el.style.fontSize = size + 'px';
      }
    };
    fit();
    let lastW = el.clientWidth;
    const ro = new ResizeObserver(() => {
      if (el.clientWidth !== lastW) {
        lastW = el.clientWidth;
        fit();
      }
    });
    ro.observe(el);
    document.fonts?.ready.then(fit).catch(() => {});
    window.addEventListener('resize', fit);
    return () => {
      ro.disconnect();
      window.removeEventListener('resize', fit);
    };
  }, [text]);

  return <h2 className="fit-title" ref={ref}>{children}</h2>;
}
