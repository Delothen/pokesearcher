import type { CSSProperties, SyntheticEvent } from 'react';

// A name drawn as an SVG, used as the background of a sprite <img> until the
// sprite itself has loaded (see .sprite-ph in base.css). `max` shortens long
// names for small boxes; w / h / font are the SVG's own size.
export function phStyle(
  name: string,
  { w = 200, h = 80, font = 16, max = 40 } = {},
  extra?: CSSProperties,
): CSSProperties {
  const t = (name.length > max ? name.slice(0, max - 1) + '…' : name)
    .replace(/&/g, '&amp;').replace(/</g, '&lt;');
  const svg =
    `<svg xmlns='http://www.w3.org/2000/svg' width='${w}' height='${h}'>` +
    `<text x='50%' y='50%' text-anchor='middle' dominant-baseline='middle' ` +
    `font-family='sans-serif' font-size='${font}' fill='#888'>${t}</text></svg>`;
  return {
    ...extra,
    ['--ph' as string]: `url("data:image/svg+xml,${encodeURIComponent(svg)}")`,
  };
}

export function markLoaded(e: SyntheticEvent<HTMLImageElement>) {
  e.currentTarget.dataset.loaded = '1';
}

// Callback ref: an image that is already cached is loaded before React could
// attach onLoad, so mark it right away.
export function markIfComplete(el: HTMLImageElement | null) {
  if (el && el.complete && el.naturalWidth) el.dataset.loaded = '1';
}
