import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { breadthDisplay, qqqTradingRows, type Breadth, type Row } from '../src/breadth.ts';
const data = JSON.parse(readFileSync(new URL('../public/data/market.json', import.meta.url), 'utf8'));
const sample: Breadth = data.rows.find((r: Row) => r.date === '2026-12-03').nasdaq100;

test('coverage boundaries: 100% full, 95% partial, below 95% hidden; do not round up', () => {
  assert.deepEqual(breadthDisplay({ ...sample, members: 100, eligible: 100, value: 0 }), { mode: 'full', value: 0 });
  assert.deepEqual(breadthDisplay({ ...sample, members: 100, eligible: 95, value: null, eligibleValue: 0 }), { mode: 'partial', value: 0 });
  assert.equal(breadthDisplay({ ...sample, members: 100000, eligible: 94999, coverage: 95 }).mode, 'hidden');
  assert.equal(breadthDisplay({ ...sample, members: 100, eligible: 99 }).mode, 'partial');
});
test('missing values stay null, including 100% coverage with absent full result', () => {
  assert.equal(breadthDisplay(null).value, null);
  assert.equal(breadthDisplay({ ...sample, value: null }).value, null);
  assert.equal(breadthDisplay({ ...sample, value: NaN }).value, null);
  assert.equal(breadthDisplay({ ...sample, members: 100, eligible: 95, eligibleValue: null }).value, null);
});
test('QQQ master timeline: 501 unique sessions, no VIX-only dates; source remains intact', () => {
  const before = JSON.stringify(data); const rows = qqqTradingRows(data.rows);
  assert.equal(rows.length, 501); assert.equal(new Set(rows.map(r => r.date)).size, 501);
  assert.ok(!rows.some(r => r.date === '2026-07-03' || r.date === '2026-09-07'));
  assert.ok(data.rows.some((r: Row) => r.date === '2026-07-03' && r.vix !== null));
  assert.equal(JSON.stringify(data), before);
});
test('all 90 historical gap sessions display original partial values for Nasdaq100', () => {
  const rows = qqqTradingRows(data.rows).filter(r => r.date >= '2026-06-29' && r.date <= '2026-11-03');
  assert.equal(rows.length, 90);
  for (const r of rows) {
    assert.equal(r.nasdaq100!.value, null);
    assert.deepEqual(breadthDisplay(r.nasdaq100), { mode: 'partial', value: r.nasdaq100!.eligibleValue });
  }
  assert.equal(breadthDisplay(data.rows.find((r: Row) => r.date === '2026-11-04').nasdaq100).mode, 'full');
});
test('both indexes use the same rule without altering stored values or bounds', () => {
  const before = JSON.stringify(data);
  for (const r of qqqTradingRows(data.rows)) for (const key of ['sp500', 'nasdaq100'] as const) {
    const b = r[key]!; const display = breadthDisplay(b);
    if (display.mode === 'full') { assert.equal(display.value, b.value); assert.equal(b.eligible, b.members); }
    if (display.mode === 'partial') { assert.equal(display.value, b.eligibleValue); assert.ok(b.eligible / b.members >= .95 && b.eligible < b.members); }
    if (b.eligible / b.members < .95) assert.equal(display.value, null);
  }
  assert.equal(JSON.stringify(data), before);
});
