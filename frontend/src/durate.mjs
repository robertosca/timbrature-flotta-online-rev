// Le durate sono ore decimali; arrotondare ai minuti solo in visualizzazione.
export function hhmm(ore) {
  if (ore === null || ore === undefined || !Number.isFinite(Number(ore))) return '—';
  const n = Number(ore);
  const minuti = Math.floor(Math.abs(n) * 60 + 0.5 + 1e-9);
  return (n < 0 && minuti ? '-' : '') + Math.floor(minuti / 60) + ':' + String(minuti % 60).padStart(2, '0');
}
export function sommaOre(rows) {
  return rows.reduce((tot, r) => tot + Number(r.ore || 0), 0);
}
