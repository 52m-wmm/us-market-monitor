#!/usr/bin/env python3
"""Personal-use, read-only probes. Python stdlib + curl; no business ingestion.

Default: Cboe only. --twelve-demo saves explicitly labelled demo evidence.
--twelve uses TWELVE_DATA_API_KEY; --barchart uses BARCHART_API_KEY.
No website scraping, credential persistence, synthetic rows, or gap filling.
"""
import argparse
import collections
import csv
import datetime as dt
import hashlib
import io
import json
import math
import os
from pathlib import Path
import subprocess
import urllib.parse


def fetch(url, path, secret=None):
    # Pass URL via stdin, so API keys do not appear in process arguments/logs.
    config = 'url = ' + json.dumps(url) + '\n'
    result = subprocess.run(
        ['curl', '--config', '-', '--silent', '--show-error', '--location',
         '--max-time', '45', '--output', str(path), '--write-out', '%{http_code}'],
        input=config, text=True, capture_output=True)
    safe_url = url.replace(secret, 'REDACTED') if secret else url
    body = path.read_bytes() if path.exists() else b''
    # Error bodies can echo the request key; remove it before preserving evidence.
    if secret and secret.encode() in body:
        body = body.replace(secret.encode(), b'REDACTED')
        path.write_bytes(body)
    return {'url': safe_url, 'http_status': result.stdout,
            'curl_exit': result.returncode, 'bytes': len(body),
            'sha256': hashlib.sha256(body).hexdigest(),
            'retrieved_at_utc': dt.datetime.now(dt.timezone.utc).isoformat()}


def inspect(rows):
    """Validate normalized date/value rows; absent weekdays are NOT trading gaps."""
    dates, bad, invalid_dates = [], [], []
    for row in rows:
        try:
            dates.append(dt.date.fromisoformat(row['date']))
        except (ValueError, TypeError):
            invalid_dates.append(row['date'])
        try:
            if not math.isfinite(float(row['value'])) or float(row['value']) < 0:
                bad.append(row['date'])
        except (ValueError, TypeError):
            bad.append(row['date'])
    unique = set(dates)
    missing = []
    if unique:
        day = min(unique)
        while day <= max(unique):
            if day.weekday() < 5 and day not in unique:
                missing.append(day.isoformat())
            day += dt.timedelta(days=1)
    return {'rows': len(rows), 'first_date': str(min(unique)) if unique else None,
            'last_date': str(max(unique)) if unique else None,
            'duplicate_dates': len(dates) - len(unique), 'invalid_dates': invalid_dates,
            'missing_or_invalid_values': bad,
            'weekend_dates': sorted(str(d) for d in unique if d.weekday() >= 5),
            'counts_by_year': dict(sorted(collections.Counter(d.year for d in dates).items())),
            'absent_weekdays_in_observed_range': missing,
            'calendar_note': 'Includes holidays. Not a verified exchange-calendar gap list.'}


def self_check():
    # Parser checks only; these fixtures are never saved as market observations.
    a = inspect([{'date': '2020-01-02', 'value': '12.47'},
                 {'date': '2020-01-02', 'value': ''}])
    assert a['duplicate_dates'] == 1 and len(a['missing_or_invalid_values']) == 1
    assert inspect([{'date': 'bad', 'value': 'NaN'}])['invalid_dates'] == ['bad']


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--twelve', action='store_true')
    parser.add_argument('--twelve-demo', action='store_true')
    parser.add_argument('--barchart', action='store_true')
    parser.add_argument('--start', default='2020-01-01')
    parser.add_argument('--end', help='Twelve end_date upper boundary; omit for latest')
    parser.add_argument('--env-file', type=Path, help='Optional local KEY=value file; never executed as shell code')
    args = parser.parse_args()
    if args.env_file:
        for line in args.env_file.read_text().splitlines():
            name, sep, value = line.strip().partition('=')
            if sep and name in ('TWELVE_DATA_API_KEY', 'BARCHART_API_KEY'):
                os.environ.setdefault(name, value.strip().strip('\"\''))
    args.out.mkdir(parents=True, exist_ok=True)
    report = {'purpose': 'personal research only', 'start': args.start,
              'twelve_account_plan': 'not independently verified', 'sources': {}}
    sources = report['sources']
    p = args.out / 'cboe-vix-history.csv'
    sources['cboe'] = fetch('https://cdn.cboe.com/api/global/us_indices/daily_prices/VIX_History.csv', p)
    if sources['cboe']['http_status'] == '200' and sources['cboe']['curl_exit'] == 0:
        raw = list(csv.DictReader(io.StringIO(p.read_text(encoding='utf-8-sig'))))
        rows = [{'date': dt.datetime.strptime(r['DATE'], '%m/%d/%Y').date().isoformat(),
                 'value': r['CLOSE']} for r in raw]
        sources['cboe']['unit'] = 'VIX index points'
        sources['cboe']['quality'] = inspect(rows)
        sources['cboe']['quality_since_start'] = inspect([r for r in rows if r['date'] >= args.start])
        sources['cboe']['blank_ohlc_cells'] = sum(not r[k].strip() for r in raw for k in ['OPEN', 'HIGH', 'LOW', 'CLOSE'])
    for mode, enabled in [('account', args.twelve), ('demo', args.twelve_demo)]:
        if not enabled:
            continue
        key = os.environ.get('TWELVE_DATA_API_KEY') if mode == 'account' else 'demo'
        name = 'twelve-' + mode
        if not key or (mode == 'account' and key == 'demo'):
            sources[name] = {'status': 'not tested: personal API key absent'}
            continue
        if mode == 'account':
            usage_path = args.out / 'twelve-account-usage.json'
            sources['twelve-account-usage'] = fetch(
                'https://api.twelvedata.com/api_usage?' + urllib.parse.urlencode({'apikey': key}), usage_path, key)
            try:
                usage = json.loads(usage_path.read_text())
                report['twelve_account_plan'] = usage.get('plan_category', 'not independently verified')
            except (ValueError, OSError):
                sources['twelve-account-usage']['parse_error'] = 'No valid API usage JSON'
        params = dict(symbol='QQQ', interval='1day', start_date=args.start,
                      outputsize=5000, adjust='none', apikey=key)
        if args.end:
            params['end_date'] = args.end
        p = args.out / (name + '-qqq.json')
        sources[name] = fetch('https://api.twelvedata.com/time_series?' + urllib.parse.urlencode(params), p, key)
        try:
            data = json.loads(p.read_text())
            values = data.get('values', [])
            sources[name].update(api_status=data.get('status'), meta=data.get('meta'), message=data.get('message'))
            if values:
                rows = [{'date': r['datetime'], 'value': r.get('close')} for r in values]
                sources[name]['quality'] = inspect(rows)
                sources[name]['blank_ohlcv_cells'] = sum(r.get(k) in (None, '') for r in values
                    for k in ['open', 'high', 'low', 'close', 'volume'])
                with (args.out / (name + '-qqq.csv')).open('w', newline='') as stream:
                    writer = csv.DictWriter(stream, fieldnames=['datetime', 'open', 'high', 'low', 'close', 'volume'])
                    writer.writeheader()
                    writer.writerows({k: r.get(k) for k in writer.fieldnames} for r in values)
                sources[name]['unit'] = 'USD per QQQ share; adjust=none'
                sources[name]['warning'] = 'Latest daily bar may be unfinished; demo does not prove Basic access.'
        except (ValueError, KeyError, TypeError):
            sources[name]['parse_error'] = 'Response is not a valid time series JSON'
    if args.barchart:
        key = os.environ.get('BARCHART_API_KEY')
        for symbol in ['$S5OH', '$NDOH']:
            # Without a key, one normal request records authentication failure only.
            params = dict(symbol=symbol, type='daily', startDate=args.start.replace('-', ''), maxRecords=5000)
            if key:
                params['apikey'] = key
            name = 'barchart-' + symbol[1:]
            p = args.out / (name + '.json')
            sources[name] = fetch('https://ondemand.websol.barchart.com/getHistory.json?' + urllib.parse.urlencode(params), p, key)
            sources[name]['authenticated'] = bool(key)
            sources[name]['data_validation'] = 'not validated; inspect authenticated results manually'
    (args.out / 'validation-report.json').write_text(json.dumps(report, indent=2, ensure_ascii=False) + '\n')
    print(json.dumps(report, indent=2, ensure_ascii=False))


if __name__ == '__main__':
    self_check()
    main()
