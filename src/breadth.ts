export type Breadth = { value: number | null; eligibleValue: number | null; coverage: number; eligible: number; members: number; lower: number; upper: number; missing: string[] };
export type Row = { date: string; qqq: number | null; vix: number | null; sp500: Breadth | null; nasdaq100: Breadth | null };
export function breadthDisplay(b: Breadth | null): { mode: 'full' | 'partial' | 'hidden'; value: number | null } {
  const valid = (v: number | null) => v !== null && Number.isFinite(v) && v >= 0 && v <= 100;
  if (!b || b.members <= 0 || b.eligible < 0 || b.eligible > b.members) return { mode: 'hidden', value: null };
  if (b.eligible === b.members && valid(b.value)) return { mode: 'full', value: b.value };
  if (b.eligible < b.members && b.eligible / b.members >= .95 && valid(b.eligibleValue)) return { mode: 'partial', value: b.eligibleValue };
  return { mode: 'hidden', value: null };
}
export function qqqTradingRows(rows: Row[]) {
  return rows.filter(r => r.qqq !== null && Number.isFinite(r.qqq) && r.qqq > 0);
}
