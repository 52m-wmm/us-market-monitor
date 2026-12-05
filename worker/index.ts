import { authorized } from './auth.ts';
import type { Row, Breadth } from '../src/breadth';

type Stored = {
  date: string; qqq: number | null; vix: number | null;
  sp500: string | null; nasdaq100: string | null;
};
const headers = { 'Cache-Control': 'private, no-store', 'X-Content-Type-Options': 'nosniff' };
function json(body: unknown, status = 200) { return Response.json(body, { status, headers }); }
function dateParam(value: string | null) {
  if (value === null) return null;
  if (!/^\d{4}-\d{2}-\d{2}$/.test(value) || !Number.isFinite(Date.parse(value + 'T00:00:00Z')) || new Date(value + 'T00:00:00Z').toISOString().slice(0, 10) !== value) throw Error('Invalid date');
  return value;
}
export default {
  async fetch(request, env) {
    // Fail closed before ALL routes, including static assets and unknown paths.
    if (!env.APP_PASSWORD) return json({ error: 'Private service unavailable' }, 503);
    if (!await authorized(request, env.APP_PASSWORD)) return new Response('Authentication required', { status: 401, headers: { ...headers, 'WWW-Authenticate': 'Basic realm="US Market Monitor", charset="UTF-8"' } });
    const url = new URL(request.url);
    if (!['GET', 'HEAD'].includes(request.method)) return new Response('Read only', { status: 405, headers: { ...headers, Allow: 'GET, HEAD' } });
    if (/(^|\/)(\.|data|scripts|worker|migrations|src)(\/|$)/.test(url.pathname) || /\.(env|csv|sql|sqlite|map)$/.test(url.pathname)) return json({ error: 'Not found' }, 404);
    if (!url.pathname.startsWith('/api/')) {
      const assetResponse = await env.ASSETS.fetch(request);
      const response = new Response(assetResponse.body, assetResponse);
      response.headers.set('Cache-Control', 'private, no-store');
      response.headers.set('X-Content-Type-Options', 'nosniff');
      return response;
    }
    if (url.pathname !== '/api/market') return json({ error: 'Not found' }, 404);
    let start: string | null, end: string | null;
    try {
      if ([...url.searchParams.keys()].some(k => !['start', 'end'].includes(k))) throw Error('Unknown parameter');
      start = dateParam(url.searchParams.get('start')); end = dateParam(url.searchParams.get('end'));
      if (start && end && start > end) throw Error('Invalid range');
    } catch { return json({ error: 'Use valid ISO start/end dates' }, 400); }
    try {
      // One D1 batch snapshot. SQL constructs the original payload without recalculating breadth.
      const results = await env.DB.batch([
        env.DB.prepare("SELECT metadata_json, (SELECT MAX(succeeded_at) FROM update_runs WHERE status='succeeded') AS last_successful_update_at, (SELECT json_group_object(metric,succeeded_at) FROM metric_updates) AS metric_updates FROM dataset WHERE id=1"),
        env.DB.prepare(`SELECT p.date,p.qqq,p.vix,
          (SELECT json_object('value',full_pct,'eligibleValue',eligible_pct,'coverage',coverage,'eligible',eligible,'members',members,'lower',lower_pct,'upper',upper_pct,'missing',json(missing_json)) FROM breadth WHERE date=p.date AND index_id='sp500') AS sp500,
          (SELECT json_object('value',full_pct,'eligibleValue',eligible_pct,'coverage',coverage,'eligible',eligible,'members',members,'lower',lower_pct,'upper',upper_pct,'missing',json(missing_json)) FROM breadth WHERE date=p.date AND index_id='nasdaq100') AS nasdaq100
          FROM prices p WHERE p.date >= ?1 AND p.date <= ?2 ORDER BY p.date LIMIT 10001`).bind(start ?? '0001-01-01', end ?? '9999-12-31')
      ]);
      const metadata = results[0].results[0] as { metadata_json: string; last_successful_update_at: string | null; metric_updates: string } | undefined;
      if (!metadata) return json({ error: 'Dataset not imported' }, 503);
      const stored = results[1].results as Stored[];
      if (stored.length > 10000) return json({ error: 'Select a smaller date range' }, 400);
      const rows: Row[] = stored.map(r => ({ ...r, sp500: r.sp500 ? JSON.parse(r.sp500) as Breadth : null, nasdaq100: r.nasdaq100 ? JSON.parse(r.nasdaq100) as Breadth : null }));
      console.log(JSON.stringify({ event: 'market_read', rows: rows.length, rows_read: results.reduce((n, r) => n + r.meta.rows_read, 0), rows_written: results.reduce((n, r) => n + r.meta.rows_written, 0) }));
      const metricUpdates = JSON.parse(metadata.metric_updates ?? '{}') as Record<string, string>;
      return request.method === 'HEAD' ? new Response(null, { headers }) : json({ ...JSON.parse(metadata.metadata_json), lastSuccessfulUpdateAt: metadata.last_successful_update_at, ...(Object.keys(metricUpdates).length ? { metricUpdates } : {}), rows });
    } catch {
      // Quota or database errors terminate this invocation; never provision a fallback.
      console.error(JSON.stringify({ event: 'market_read_failed', action: 'stop', reason: 'database_or_quota_error' }));
      return json({ error: 'Data unavailable; task stopped' }, 503);
    }
  }
} satisfies ExportedHandler<Env>;
