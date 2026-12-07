export function ChipGroup({ options, value = [], onChange, multi = true, swatches, render, className = '' }) {
  const toggle = o => {
    if (multi) onChange(value.includes(o) ? value.filter(x => x !== o) : [...value, o]);
    else onChange(value.includes(o) ? [] : [o]);
  };
  return (
    <div className={`chip-row ${className}`} role="group">
      {options.map(o => (
        <button key={o} className="chip" aria-pressed={value.includes(o)} onClick={() => toggle(o)}>
          {swatches?.[o] && <span className="chip__dot" style={{ background: swatches[o] }} />}
          {render ? render(o) : o}
        </button>
      ))}
    </div>
  );
}

export function Segmented({ options, value, onChange, label }) {
  return (
    <div className="segmented" role="tablist" aria-label={label}>
      {options.map(o => (
        <button key={o} role="tab" aria-selected={value === o} className="segmented__btn" onClick={() => onChange(o)}>{o}</button>
      ))}
    </div>
  );
}
