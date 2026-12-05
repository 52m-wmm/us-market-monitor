#!/usr/bin/env python3
"""Independent personal-research validator; no trading, cloud resources or imputation.
Default is offline preflight. --fetch uses personal Alpaca credentials, then computes.
Memberships and raw data must remain local. No third-party repository code is run.
"""
import argparse
from bisect import bisect_right
import csv
import datetime as dt
import hashlib
import json
import math
import os
from pathlib import Path
import subprocess
import time
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.parse import urlencode
from zoneinfo import ZoneInfo


def read_members(path):
    rows = []
    with path.open() as f:
        for row in csv.DictReader(f):
            day = dt.date.fromisoformat(row['date'])
            tickers = row['tickers'].split(',')
            if not tickers or any(not t or t != t.strip() for t in tickers) or len(set(tickers)) != len(tickers):
                raise ValueError('Invalid/duplicate membership tickers: ' + str(day))
            rows.append((day, set(tickers)))
    if not rows or any(a[0] >= b[0] for a, b in zip(rows, rows[1:])):
        raise ValueError('Membership dates must be unique and ascending')
    return rows


def members_at(rows, day):
    pos = bisect_right([r[0] for r in rows], day) - 1
    if pos < 0:
        raise ValueError('No baseline membership for ' + str(day))
    return rows[pos][1]


def intervals(rows, start, end):
    """Keep separate ticker membership episodes; never join disjoint reused symbols."""
    active = {s: start for s in members_at(rows, start)}
    result = []
    for day, members in rows:
        if not start < day <= end:
            continue
        for symbol in set(active) - members:
            result.append((symbol, active.pop(symbol), day - dt.timedelta(days=1)))
        for symbol in members - set(active):
            active[symbol] = day
    return sorted(result + [(s, day, end) for s, day in active.items()])


def usable_window(prices, sessions, position):
    # Exact expected sessions: a missing price breaks the window; no stale rolling MA.
    window = sessions[position - 99:position + 1] if position >= 99 else []
    if len(window) != 100 or any(day not in prices for day in window):
        return None
    values = [prices[day] for day in window]
    return values[-1] > math.fsum(values) / 100


def breadth_counts(active, series, sessions, position):
    outcomes = [(symbol, usable_window(series[symbol, asof], sessions, position))
                for symbol, asof in active]
    missing = [symbol for symbol, value in outcomes if value is None]
    return len(outcomes), len(outcomes) - len(missing), sum(value is True for _, value in outcomes), missing


class Alpaca:
    def __init__(self, out, key, secret, cache=None):
        self.out, self.key, self.secret = out, key, secret
        self.last = 0
        self.log = []
        self.lock = threading.Lock()
        self.cache = {}
        if cache and (cache / 'requests.json').exists():
            for item in json.loads((cache / 'requests.json').read_text()):
                if item['http'] == '200' and not item['curl_exit']:
                    self.cache[item['url']] = (cache / item['file'], item['sha256'])

    def get(self, host, route, params, label):
        url = 'https://' + host + route + '?' + urlencode(params)
        if url in self.cache:
            cached, digest = self.cache[url]
            raw = cached.read_bytes()
            if hashlib.sha256(raw).hexdigest() == digest:
                parsed = json.loads(raw)
                cached_name = label + '-cache.json'
                (self.out / cached_name).write_bytes(raw)
                with self.lock:
                    self.log.append({'url': url, 'http': '200', 'curl_exit': 0, 'file': cached_name,
                        'sha256': digest, 'reused': True,
                        'at_utc': dt.datetime.now(dt.timezone.utc).isoformat()})
                    (self.out / 'requests.json').write_text(json.dumps(self.log, indent=2))
                return parsed
        for attempt in range(3):
            path = self.out / (label + '-attempt' + str(attempt) + '.json')
            with self.lock:
                time.sleep(max(0, .35 - (time.monotonic() - self.last)))
                self.last = time.monotonic()
            config = '\n'.join(['url = ' + json.dumps(url),
                'header = ' + json.dumps('APCA-API-KEY-ID: ' + self.key),
                'header = ' + json.dumps('APCA-API-SECRET-KEY: ' + self.secret)]) + '\n'
            r = subprocess.run(['curl', '--config', '-', '--compressed', '--silent', '--show-error',
                '--max-time', '45', '--output', str(path), '--write-out', '%{http_code}'],
                input=config, text=True, capture_output=True)
            raw = path.read_bytes() if path.exists() else b''
            for credential in (self.key, self.secret):
                raw = raw.replace(credential.encode(), b'REDACTED')
            path.write_bytes(raw)
            with self.lock:
                self.log.append({'url': url, 'http': r.stdout, 'curl_exit': r.returncode,
                    'file': path.name, 'sha256': hashlib.sha256(raw).hexdigest(),
                    'at_utc': dt.datetime.now(dt.timezone.utc).isoformat()})
                (self.out / 'requests.json').write_text(json.dumps(self.log, indent=2))
            if r.stdout == '429' and attempt < 2:
                time.sleep(20)
                continue
            if (r.returncode or r.stdout.startswith('5')) and attempt < 2:
                time.sleep(2)
                continue
            if r.returncode or r.stdout != '200':
                raise RuntimeError('Alpaca request failed; see requests.json: ' + label)
            return json.loads(raw)
        raise RuntimeError('Rate limit persisted')

    def bars(self, symbols, start, end, asof, adjustment, label, limit=2000, end_by=None):
        zone = ZoneInfo('America/New_York')
        end_stamp = dt.datetime.combine(end, dt.time(23, 59, 59), zone)
        if end_by is not None:
            end_stamp = min(end_stamp, end_by.astimezone(zone))
        params = dict(symbols=','.join(symbols), timeframe='1Day', feed='sip',
            start=dt.datetime.combine(start, dt.time.min, zone).isoformat(),
            end=end_stamp.isoformat(), asof=str(asof),
            adjustment=adjustment, limit=limit, sort='asc')
        # Decode exchange dates explicitly, including DST.
        result, seen, page = {}, set(), 0
        while True:
            data = self.get('data.alpaca.markets', '/v2/stocks/bars', params, label + '-p' + str(page))
            for symbol, bars in data.get('bars', {}).items():
                if symbol not in symbols:
                    raise ValueError('Unexpected returned ticker ' + symbol)
                prices = result.setdefault(symbol, {})
                for bar in bars:
                    day = dt.datetime.fromisoformat(bar['t'].replace('Z', '+00:00')).astimezone(ZoneInfo('America/New_York')).date()
                    close = float(bar['c'])
                    if not math.isfinite(close) or close <= 0 or day in prices:
                        raise ValueError('Invalid/duplicate daily close for ' + symbol)
                    prices[day] = close
            token = data.get('next_page_token')
            if not token:
                return result
            if token in seen:
                raise ValueError('Pagination token repeated')
            seen.add(token)
            params['page_token'] = token
            page += 1


def self_check():
    # In-memory algorithm assertions only; no fabricated market data is saved.
    days = [dt.date(2020, 1, 1) + dt.timedelta(days=i) for i in range(101)]
    assert usable_window(dict.fromkeys(days, 1), days, 100) is False
    prices = dict.fromkeys(days, 1)
    prices[days[-1]] = 2
    assert usable_window(prices, days, 100) is True
    del prices[days[-10]]
    assert usable_window(prices, days, 100) is None
    assert members_at([(days[0], {'A'}), (days[5], {'B'})], days[4]) == {'A'}
    assert len(intervals([(days[0], {'A'}), (days[5], {'B'}), (days[9], {'A'})], days[0], days[10])) == 3


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--members', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--start', type=dt.date.fromisoformat, default=dt.date(2024, 12, 4))
    parser.add_argument('--end', type=dt.date.fromisoformat, default=dt.date(2026, 12, 3))
    parser.add_argument('--membership-through', type=dt.date.fromisoformat, required=True,
        help='Audited provenance cutoff, not the last change date')
    parser.add_argument('--env-file', type=Path)
    parser.add_argument('--membership-blocks', type=Path, help='JSON of known invalid date ranges per index')
    parser.add_argument('--reuse-from', type=Path, help='Reuse only hash-verified successful identical requests')
    parser.add_argument('--fetch', action='store_true')
    args = parser.parse_args()
    if args.start > args.end:
        parser.error('start must not follow end')
    args.out.mkdir(parents=True, exist_ok=True)
    if args.env_file:
        for line in args.env_file.read_text().splitlines():
            name, sep, value = line.strip().partition('=')
            if sep and name in ('APCA_API_KEY_ID', 'APCA_API_SECRET_KEY'):
                os.environ.setdefault(name, value.strip().strip('\"\''))
    members = {index: read_members(args.members / filename) for index, filename in
        [('sp500', 'sp500_components_history.csv'), ('nasdaq100', 'nasdaq100_components_history.csv')]}
    blocks = json.loads(args.membership_blocks.read_text()) if args.membership_blocks else {}
    plans = {index: intervals(rows, args.start, args.end) for index, rows in members.items()}
    episodes = sorted(set((s, a) for plan in plans.values() for s, a, b in plan))
    report = {'start': str(args.start), 'end': str(args.end),
        'membership_provenance_through': str(args.membership_through),
        'membership_status': 'candidate third-party snapshots, not certified historical completeness',
        'symbols': len(set(s for s, a in episodes)), 'symbol_asof_episodes': len(episodes),
        'feed': 'sip', 'breadth_adjustment': 'split', 'qqq_adjustment': 'raw',
        'fetch_status': 'not requested', 'missing_rate': None, 'comparison_error_pp': None,
        'inputs': {index: {'snapshots': len(rows), 'last_change': str(rows[-1][0])} for index, rows in members.items()}}
    report_path = args.out / 'run-report.json'
    report_path.write_text(json.dumps(report, indent=2))
    with (args.out / 'request-plan.csv').open('w', newline='') as f:
        w = csv.writer(f); w.writerow(['symbol', 'asof']); w.writerows(episodes)
    if not args.fetch:
        print(json.dumps(report, indent=2)); return
    key, secret = os.environ.get('APCA_API_KEY_ID'), os.environ.get('APCA_API_SECRET_KEY')
    if not key or not secret:
        report['fetch_status'] = 'not tested: personal Alpaca credentials absent'
        report_path.write_text(json.dumps(report, indent=2)); print(report['fetch_status']); return
    api = Alpaca(args.out, key, secret, args.reuse_from)
    try:
        if args.end >= dt.datetime.now(ZoneInfo('America/New_York')).date():
            raise ValueError('Use a fully closed historical day as end')
        calendar = api.get('paper-api.alpaca.markets', '/v2/calendar',
            {'start': str(args.start - dt.timedelta(days=300)), 'end': str(args.end)}, 'calendar')
        sessions = sorted(dt.date.fromisoformat(r['date']) for r in calendar)
        first = bisect_right(sessions, args.start - dt.timedelta(days=1))
        if first < 100:
            raise ValueError('Fewer than 100 trading sessions before output start')
        fetch_start = sessions[first - 100] - dt.timedelta(days=1)
        # Force real pagination on a small QQQ probe before full fetching.
        probe = api.bars(['QQQ'], sessions[-5], args.end, args.end, 'raw', 'sip-pagination-probe', limit=2)
        if set(probe.get('QQQ', {})) != set(sessions[-5:]):
            raise ValueError('QQQ pagination probe did not return all five expected sessions')
        report['sip_pagination_probe'] = 'passed: five sessions with page limit two'
        qqq = api.bars(['QQQ'], fetch_start, args.end, args.end, 'raw', 'qqq-raw').get('QQQ', {})
        with (args.out / 'qqq-raw.csv').open('w', newline='') as f:
            w = csv.writer(f); w.writerow(['date', 'close_usd']); w.writerows(sorted(qqq.items()))
        series = {}
        jobs = []
        for asof in sorted(set(a for s, a in episodes)):
            symbols = [s for s, a in episodes if a == asof]
            for offset in range(0, len(symbols), 50):
                chunk = symbols[offset:offset + 50]
                jobs.append((asof, offset, chunk))
        def fetch_job(job):
            asof, offset, chunk = job
            return job, api.bars(chunk, fetch_start, args.end, asof, 'split', 'episode-' + str(asof) + '-' + str(offset))
        with ThreadPoolExecutor(max_workers=4) as pool:
            for future in as_completed([pool.submit(fetch_job, job) for job in jobs]):
                (asof, offset, chunk), batch = future.result()
                for symbol in chunk:
                    series[symbol, asof] = batch.get(symbol, {})
                print('Fetched asof batch', asof, offset, 'symbols', len(chunk), flush=True)
        with (args.out / 'constituent-closes.csv').open('w', newline='') as f:
            w = csv.writer(f)
            w.writerow(['symbol','asof','date','close_usd','adjustment','feed'])
            for (symbol, asof), prices in sorted(series.items()):
                w.writerows((symbol, asof, day, value, 'split', 'sip') for day, value in sorted(prices.items()))
        per_index = {}
        total_slots, missing_slots, complete = 0, 0, 0
        with (args.out / 'breadth.csv').open('w', newline='') as f:
            w = csv.writer(f)
            w.writerow(['index','date','members','eligible','above_sma100','missing','missing_rate',
                'pct_among_eligible','pct_full_membership','lower_bound_pct','upper_bound_pct','status','missing_symbols'])
            for index, plan in plans.items():
                index_slots, index_missing, current_missing = 0, 0, 0
                for position in range(first, len(sessions)):
                    day = sessions[position]
                    active = [(s, a) for s, a, b in plan if a <= day <= b]
                    n, valid, above, missing = breadth_counts(active, series, sessions, position)
                    known_bad = any(r['start'] <= str(day) <= r['end'] for r in blocks.get(index, []))
                    verified_period = day <= args.membership_through and not known_bad
                    total_slots += n; missing_slots += len(missing)
                    index_slots += n; index_missing += len(missing)
                    current_missing += sum(day not in series[s,a] for s,a in active)
                    status = 'candidate_complete' if not missing else 'price_gaps'
                    if not verified_period: status = 'membership_unverified_after_cutoff'
                    if known_bad: status = 'membership_known_error'
                    full = 100 * above / n if n and not missing and verified_period else ''
                    complete += full != ''
                    w.writerow([index, day, n, valid, above, len(missing),len(missing)/n if n else '',
                        100*above/valid if valid else '', full,
                        100*above/n if n else '',100*(above+len(missing))/n if n else '',status,','.join(missing)])
                per_index[index] = {'expected_member_days': index_slots, 'missing_member_days': index_missing,
                    'missing_rate': index_missing/index_slots if index_slots else None,
                    'missing_current_close_days': current_missing,
                    'missing_current_close_rate': current_missing/index_slots if index_slots else None}
        report.update(fetch_status='completed', expected_member_days=total_slots,
            missing_member_days=missing_slots, missing_rate=missing_slots/total_slots if total_slots else None,
            candidate_complete_index_days=complete, extra_warmup_sessions=100,
            per_index=per_index,
            comparison_error_pp=None, comparison_status='not compared; requires date-matched reference rows')
    except (RuntimeError, ValueError, KeyError, OSError) as e:
        report['fetch_status'] = 'failed: ' + str(e)
    finally:
        report_path.write_text(json.dumps(report, indent=2))
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    self_check()
    main()
