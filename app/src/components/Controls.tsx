// What a setting is changed with: a switch, a choice among a few laid side by side, a slider
// along a few stops.

/** A switch: on or off, at once. */
export function Toggle({ on, onChange, disabled }: { on: boolean; onChange: (v: boolean) => void; disabled?: boolean }) {
  return (
    <button
      role="switch"
      aria-checked={on}
      disabled={disabled}
      onClick={() => onChange(!on)}
      className={`relative h-5 w-9 shrink-0 rounded-full transition-colors disabled:opacity-50 ${on ? "bg-accent" : "bg-line"}`}
    >
      <span className={`absolute top-0.5 size-4 rounded-full bg-white shadow transition-all ${on ? "left-4.5" : "left-0.5"}`} />
    </button>
  );
}

/** One of a few, all in sight: the chosen one stands out. */
export function Segmented<T extends string | number>({ value, options, onChange, disabled }: {
  value: T | null;
  options: readonly (readonly [T, string])[];
  onChange: (v: T) => void;
  disabled?: boolean;
}) {
  return (
    <div role="radiogroup" className="inline-flex max-w-full flex-wrap rounded-lg bg-chip p-0.5">
      {options.map(([v, label]) => (
        <button key={v} role="radio" aria-checked={v === value} disabled={disabled} onClick={() => v !== value && onChange(v)}
          className={`rounded-md px-3 py-1 text-sm transition-colors disabled:opacity-50 ${
            v === value ? "bg-panel text-fg shadow-sm ring-1 ring-line" : "text-fg-soft hover:text-fg"}`}>
          {label}
        </button>
      ))}
    </div>
  );
}

/** A value along a few stops (not evenly apart in what they mean: the slider goes by their
 * order), and what it's at, said beside it. */
export function Slider<T extends number>({ value, stops, onChange, label }: {
  value: T;
  stops: readonly (readonly [T, string])[];
  onChange: (v: T) => void;
  label?: string; // (for a screen reader: what it sets)
}) {
  const at = Math.max(0, stops.findIndex(([v]) => v === value));
  const last = stops.length - 1;
  return (
    <span className="flex min-w-0 items-center gap-4">
      <input type="range" aria-label={label} aria-valuetext={stops[at][1]} min={0} max={last} step={1} value={at}
        onChange={(e) => onChange(stops[Number(e.target.value)][0])}
        className="slider w-64 max-w-full" style={{ "--at": `${(100 * at) / last}%` } as React.CSSProperties} />
      <span className="shrink-0 text-sm text-fg-soft tabular-nums">{stops[at][1]}</span>
    </span>
  );
}
