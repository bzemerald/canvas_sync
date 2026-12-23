// What a setting is changed with: a switch, a choice among a few laid side by side.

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
      <span className={`absolute top-0.5 size-4 rounded-full shadow transition-all ${on ? "left-4.5 bg-on-accent" : "left-0.5 bg-white"}`} />
    </button>
  );
}

/** One of a few, all in sight: the chosen one stands out. (A choice's name can have an icon in it.) */
export function Segmented<T extends string | number>({ value, options, onChange, disabled }: {
  value: T | null;
  options: readonly (readonly [T, React.ReactNode])[];
  onChange: (v: T) => void;
  disabled?: boolean;
}) {
  return (
    <div role="radiogroup" className="inline-flex max-w-full flex-wrap rounded-lg bg-chip p-0.5">
      {options.map(([v, label]) => (
        <button key={v} role="radio" aria-checked={v === value} disabled={disabled} onClick={() => v !== value && onChange(v)}
          className={`flex items-center gap-1.5 rounded-md px-3 py-1 text-sm transition-colors disabled:opacity-50 ${
            v === value ? "bg-panel text-fg shadow-sm ring-1 ring-line" : "text-fg-soft hover:text-fg"}`}>
          {label}
        </button>
      ))}
    </div>
  );
}
