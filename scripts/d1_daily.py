#!/usr/bin/env python3
"""Permission-gated D1 updates and local rolling-cache bootstrap."""
import argparse
import csv
import datetime as dt
import json
import math
import os
import re
import subprocess
import tempfile
import urllib.error
import urllib.request
from pathlib import Path

from alpaca_breadth_validation import Alpaca
from daily_update import NY, ROOT, due_sessions, permission_blocks, retry_transient

# Keep capacity for other projects and allow for analytics lag.
READ_CEILING = 4_500_000
WRITE_CEILING = 80_000
POLICY = ROOT / 'config/update-sources.json'
QQQ_INSERT = 'INSERT INTO prices(date,qqq) VALUES(?,?) ON CONFLICT(date) DO UPDATE SET qqq=excluded.qqq WHERE prices.qqq IS NULL'


class D1:
    def __init__(self, token):
        self.account = os.environ.get('CLOUDFLARE_ACCOUNT_ID', '')
        database = os.environ.get('CLOUDFLARE_D1_DATABASE_ID', '')
        if (not token or not re.fullmatch(r'[a-f0-9]{32}', self.account)
                or not re.fullmatch(r'[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}', database)
                or database == '00000000-0000-0000-0000-000000000000'):
            raise SystemExit('STOP: missing credential or invalid Cloudflare identifiers')
        self.token = token
        self.path = f'/accounts/{self.account}/d1/database/{database}'
        if self.request(self.path)['result']['name'] != 'us-market-monitor':
            raise SystemExit('STOP: unexpected D1 database name')
        self.read = self.written = 0
        self.initial_usage = None

    def request(self, path, payload=None):
        headers = {'Authorization': 'Bearer ' + self.token, 'Content-Type': 'application/json'}
        body = None if payload is None else json.dumps(payload, allow_nan=False).encode()
        req = urllib.request.Request('https://api.cloudflare.com/client/v4' + path, body, headers)
        with urllib.request.urlopen(req, timeout=20) as response:
            result = json.load(response)
        if result.get('errors') or result.get('success') is False:
            raise RuntimeError('Cloudflare refused the request')
        return result

    def check_budget(self, reads=0, writes=0):
        now = dt.datetime.now(dt.timezone.utc)
        start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        query = '''query($account: string!, $start: Time!, $end: Time!) {
          viewer { accounts(filter: {accountTag: $account}) {
            d1AnalyticsAdaptiveGroups(limit: 2, filter: {datetime_geq: $start, datetime_lt: $end}) {
              sum { rowsRead rowsWritten }
            }
          } } }'''
        variables = dict(account=self.account, start=start.isoformat(), end=now.isoformat())
        accounts = retry_transient(lambda: self.request('/graphql', dict(query=query, variables=variables)))['data']['viewer']['accounts']
        if len(accounts) != 1:
            raise RuntimeError('D1 account usage unavailable')
        groups = accounts[0]['d1AnalyticsAdaptiveGroups']
        if len(groups) > 1:
            raise RuntimeError('Unexpected D1 usage result')
        totals = groups[0]['sum'] if groups else {'rowsRead': 0, 'rowsWritten': 0}
        used = (totals['rowsRead'], totals['rowsWritten'])
        if any(type(value) is not int or value < 0 for value in used):
            raise RuntimeError('Invalid D1 usage result')
        if self.initial_usage is None:
            self.initial_usage = (*used, start)
        initial_read, initial_write, initial_start = self.initial_usage
        if initial_start != start or max(used[0], initial_read + self.read) + reads > READ_CEILING or max(used[1], initial_write + self.written) + writes > WRITE_CEILING:
            raise RuntimeError('D1 shared quota budget exceeded')

    def batch(self, statements, *, reads, writes=0):
        self.check_budget(reads, writes)
        payload = {'batch': [{'sql': sql, 'params': params} for sql, params in statements]}
        # A timed-out write may already have committed. A later invocation rechecks
        # the watermark or reruns the same idempotent import slice.
        result = self.request(self.path + '/query', payload) if writes else retry_transient(lambda: self.request(self.path + '/query', payload))
        rows = result['result']
        if len(rows) != len(statements) or any(not row['success'] for row in rows):
            raise RuntimeError('D1 batch failed')
        self.read += sum(row['meta']['rows_read'] for row in rows)
        self.written += sum(row['meta']['rows_written'] for row in rows)
        return rows


def update_qqq(db):
    baseline = db.batch([('SELECT MAX(date) AS watermark FROM prices WHERE qqq IS NOT NULL', [])], reads=10000)
    watermark = baseline[0]['results'][0]['watermark']
    if not watermark:
        raise RuntimeError('Import licensed QQQ baseline first')
    now = dt.datetime.now(dt.timezone.utc)
    start = dt.date.fromisoformat(watermark) + dt.timedelta(days=1)
    end = now.astimezone(NY).date()
    if start > end:
        return 0
    if (end - start).days > 14:
        raise RuntimeError('QQQ backlog exceeds the 14-calendar-day window')
    with tempfile.TemporaryDirectory() as directory:
        client = Alpaca(Path(directory), os.environ['APCA_API_KEY_ID'], os.environ['APCA_API_SECRET_KEY'])
        if not client.key or not client.secret:
            raise RuntimeError('Missing Alpaca credentials')
        calendar = client.get('paper-api.alpaca.markets', '/v2/calendar', {'start': start, 'end': end}, 'calendar')
        days = [dt.date.fromisoformat(day) for day in due_sessions(calendar, watermark, now)]
        if not days:
            return 0
        if len(days) > 5 or any(not start <= day <= end for day in days):
            raise RuntimeError('QQQ calendar outside allowed update window')
        bars = client.bars(['QQQ'], days[0], days[-1], days[-1], 'raw', 'qqq').get('QQQ', {})
        if any(day not in bars for day in days):
            raise RuntimeError('QQQ final close missing')
    stamp = dt.datetime.now(dt.timezone.utc).isoformat()
    metadata_sql = "UPDATE dataset SET metadata_json=json_set(metadata_json,'$.end',max(json_extract(metadata_json,'$.end'),?),'$.updatedAt',?) WHERE id=1"
    statements = [(QQQ_INSERT, [day.isoformat(), bars[day]]) for day in days]
    statements.append((metadata_sql, [days[-1].isoformat(), stamp]))
    # The existing all-metric receipt remains reserved for a complete publication.
    db.batch(statements, reads=50, writes=3 * len(statements))
    return len(days)


def bootstrap_qqq(db, path):
    data = json.loads(path.read_text())
    rows = sorted((str(dt.date.fromisoformat(row['date'])), row['qqq'])
                  for row in data['rows'] if row['qqq'] is not None)
    if (not 0 < len(rows) <= 2000 or len({day for day, _ in rows}) != len(rows)
            or any(not math.isfinite(close) or close <= 0 for _, close in rows)):
        raise ValueError('Invalid QQQ baseline')
    for offset in range(0, len(rows), 50):
        chunk = rows[offset:offset + 50]
        db.batch([(QQQ_INSERT, row) for row in chunk], reads=3 * len(chunk), writes=3 * len(chunk))
    metadata = dict(start=rows[0][0], end=rows[-1][0], updatedAt=data['updatedAt'],
                    sources=[{'label': 'Alpaca SIP · QQQ 原始收盘',
                              'url': 'https://docs.alpaca.markets/us/docs/about-market-data-api'}])
    db.batch([('INSERT INTO dataset VALUES(1,?) ON CONFLICT DO NOTHING',
               [json.dumps(metadata, ensure_ascii=False)])], reads=3, writes=3)


def cache_rows(path, start, end):
    with path.open(newline='') as stream:
        for row in csv.DictReader(stream):
            day = dt.date.fromisoformat(row['date'])
            if start <= day <= end:
                dt.date.fromisoformat(row['asof'])
                close = float(row['close_usd'])
                if not math.isfinite(close) or close <= 0 or not row['symbol'] or row['adjustment'] != 'split' or row['feed'] != 'sip':
                    raise ValueError('Invalid constituent close')
                yield (str(day), row['symbol'], row['asof'], close)


def bootstrap_cache(db, path, start, end):
    rows = list(cache_rows(path, start, end))
    if not 0 < len(rows) <= 20_000 or len({row[:3] for row in rows}) != len(rows):
        raise RuntimeError('Select a nonempty unique slice of at most 20,000 cache rows')
    db.check_budget(reads=len(rows) * 2, writes=len(rows) * 3)
    for offset in range(0, len(rows), 1000):
        chunk = rows[offset:offset + 1000]
        statements = []
        # D1 allows 100 parameters per statement (25 rows × 4 parameters).
        for index in range(0, len(chunk), 25):
            group = chunk[index:index + 25]
            block = 'INSERT INTO constituent_closes VALUES ' + ','.join(['(?,?,?,?)'] * len(group)) + ' ON CONFLICT DO NOTHING'
            statements.append((block, [value for row in group for value in row]))
        db.batch(statements, reads=2 * len(chunk), writes=3 * len(chunk))
    print(f'Cache slice processed: {len(rows)} rows; D1 writes: {db.written}')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--cache', type=Path)
    mode.add_argument('--qqq-baseline', type=Path)
    parser.add_argument('--start', type=dt.date.fromisoformat)
    parser.add_argument('--end', type=dt.date.fromisoformat)
    parser.add_argument('--local-oauth', action='store_true')
    args = parser.parse_args()
    policy = json.loads(POLICY.read_text())
    blocked = permission_blocks(policy)
    if args.cache:
        cache = policy.get('constituent_cache', {})
        if cache.get('enabled') is not True or cache.get('private_cloud') != 'confirmed':
            raise SystemExit('STOP: constituent cache storage permission unresolved')
        if not args.start or not args.end or args.start > args.end:
            parser.error('Cache import requires an explicit date slice')
    elif 'qqq' in blocked:
        if args.qqq_baseline:
            raise SystemExit('STOP: QQQ permission unresolved')
        print('Stopped before provider and D1 calls: QQQ permission unresolved. Other metrics require their own source approval and wiring.')
        return
    token = os.environ.get('CLOUDFLARE_D1_WRITE_TOKEN')
    if args.local_oauth:
        command = [str(ROOT / 'node_modules/.bin/wrangler'), 'auth', 'token', '--json']
        env = {**os.environ, 'CLOUDFLARE_LOAD_DEV_VARS_FROM_DOT_ENV': 'false'}
        token = json.loads(subprocess.run(command, capture_output=True, text=True, env=env, check=True).stdout)['token']
    db = D1(token)
    if args.cache:
        bootstrap_cache(db, args.cache, args.start, args.end)
    elif args.qqq_baseline:
        bootstrap_qqq(db, args.qqq_baseline)
    else:
        print(f'QQQ sessions processed: {update_qqq(db)}')
        print(f'D1 rows read: {db.read}; rows written: {db.written}')


if __name__ == '__main__':
    try:
        main()
    except RuntimeError as error:
        raise SystemExit(f'STOP: {error}') from None
    except (OSError, subprocess.SubprocessError, ValueError, KeyError) as error:
        code = f' HTTP {error.code}' if isinstance(error, urllib.error.HTTPError) else ''
        raise SystemExit(f'STOP: {type(error).__name__}{code}') from None
