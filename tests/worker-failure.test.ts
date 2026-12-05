import { test } from 'node:test';
import assert from 'node:assert/strict';
import { timingSafeEqual } from 'node:crypto';
Object.assign(crypto.subtle, { timingSafeEqual: (a: ArrayBuffer, b: ArrayBuffer) => timingSafeEqual(Buffer.from(a), Buffer.from(b)) });
import worker from '../worker/index.ts';
test('D1 quota failure stops reads with 503, logs error and never retries or provisions', async () => {
  let calls = 0; const logs: string[] = []; const original = console.error;
  console.error = v => logs.push(v);
  try {
    const env = { APP_PASSWORD: 'test-only', DB: { prepare: () => ({ bind() { return this; } }), batch: async () => { calls++; throw Error('quota failure'); } } };
    const response = await worker.fetch(new Request('http://localhost/api/market', { headers: {Authorization: 'Basic '+btoa('research:test-only')} }), env, {});
    assert.equal(response.status,503); assert.equal(calls,1);
    assert.equal(JSON.parse(logs[0]).action,'stop');
  } finally { console.error = original; }
});
