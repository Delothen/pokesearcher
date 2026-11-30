import type { ChangeEvent } from 'react';

// A number field whose spinner arrows follow the site's theme (the browser's
// own arrows can't be coloured). The input itself is the same <input> as
// before; the arrows are two small buttons laid over its right edge.
export function NumberInput({
  value,
  min,
  max,
  onChange,
  onStep,
  className,
  'aria-label': ariaLabel,
}: {
  value: number;
  min: number;
  max: number;
  onChange: (e: ChangeEvent<HTMLInputElement>) => void;
  onStep: (next: number) => void;     // the new value, already clamped
  className?: string;
  'aria-label'?: string;
}) {
  const step = (d: number) =>
    onStep(Math.max(min, Math.min(max, (Number.isFinite(value) ? value : min) + d)));
  return (
    <span className="num-input">
      <input
        type="number"
        className={className}
        min={min}
        max={max}
        value={value}
        onChange={onChange}
        aria-label={ariaLabel}
      />
      <span className="num-steps">
        <button
          type="button"
          className="num-up"
          tabIndex={-1}
          aria-label="Increase"
          disabled={value >= max}
          onClick={() => step(1)}
        />
        <button
          type="button"
          className="num-down"
          tabIndex={-1}
          aria-label="Decrease"
          disabled={value <= min}
          onClick={() => step(-1)}
        />
      </span>
    </span>
  );
}
