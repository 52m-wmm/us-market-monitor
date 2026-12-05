import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
const origin = process.env.TEST_ORIGIN ?? 'http://127.0.0.1:8787';
const secret = readFileSync(new URL('../.dev.vars', import.meta.url), 'utf8').split('\n').find(line => line.startsWith('APP_PASSWORD=')).slice('APP_PASSWORD='.length).trim();
const authFetch = (url, options = {}) => fetch(url, { ...options, headers: { ...options.headers, Authorization: 'Basic ' + Buffer.from('research:' + secret).toString('base64') } });
const source = JSON.parse(readFileSync(new URL('../public/data/market.json', import.meta.url), 'utf8'));
test('D1 API preserves every real observation, missing value, bounds and provenance', async () => {
  const response = await authFetch(origin + '/api/market'); assert.equal(response.status,200);
  assert.equal(response.headers.get('cache-control'),'private, no-store');
  const { lastSuccessfulUpdateAt, ...observations } = await response.json();
  assert.equal(lastSuccessfulUpdateAt, null); assert.deepEqual(observations,source);
});
test('range filtering and 90-session breadth regression through API', async () => {
  const data = await (await authFetch(origin+'/api/market?start=2026-06-29&end=2026-11-03')).json();
  const sessions = data.rows.filter(r=>r.qqq!==null); assert.equal(sessions.length,90);
  assert.ok(sessions.every(r=>r.nasdaq100.value===null && r.nasdaq100.eligibleValue!==null && r.nasdaq100.eligible/r.nasdaq100.members>=.95));
  const empty = await (await authFetch(origin+'/api/market?start=2000-01-01&end=2000-01-02')).json(); assert.deepEqual(empty.rows,[]);
});
test('reject invalid queries, writes, secrets and raw data paths',async()=>{
  for(const query of ['start=2026-02-30','start=2027-01-01&end=2026-01-01','start=oops','sql=DROP']) assert.equal((await authFetch(origin+'/api/market?'+query)).status,400);
  for(const method of ['POST','PUT','DELETE']) assert.equal((await authFetch(origin+'/api/market',{method})).status,405);
  for(const path of ['/.env','/.dev.vars','/data/market.json','/data/source-validation/raw.csv','/api/unknown']) assert.equal((await authFetch(origin+path)).status,404);
  assert.equal((await authFetch(origin+'/')).status,200);
});

test('all anonymous/wrong-password requests fail before page, data or asset access',async()=>{
  for(const path of ['/','/api/market','/assets/index.js','/unknown','/.env']) {
    const response = await fetch(origin+path); assert.equal(response.status,401); assert.ok(response.headers.get('www-authenticate'));
    assert.equal((await fetch(origin+path,{headers:{Authorization:'Basic '+Buffer.from('research:wrong').toString('base64')}})).status,401);
  }
});
