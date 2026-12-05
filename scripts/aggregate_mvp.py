#!/usr/bin/env python3
"""Export only allowlisted market observations for the local MVP. Never read secrets."""
import argparse
import csv
import datetime as dt
import hashlib
import json
import math
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / 'data/source-validation/2026-12-04/alpaca-breadth/accepted-run'
FILES = {'qqq': BASE / 'qqq-raw.csv', 'breadth': BASE / 'breadth.csv',
         'vix': ROOT / 'data/source-validation/2026-12-04/latest/cboe-vix-history.csv'}

def number(value):
    if value in ('', None): return None
    n = float(value)
    if not math.isfinite(n): raise ValueError('Non-finite source value')
    return n

def aggregate():
    with FILES['qqq'].open() as f: qqq = {r['date']: number(r['close_usd']) for r in csv.DictReader(f)}
    with FILES['breadth'].open() as f: raw = list(csv.DictReader(f))
    start, end = min(r['date'] for r in raw), max(r['date'] for r in raw)
    rows = {}
    def row(day):
        return rows.setdefault(day, {'date': day, 'qqq': None, 'vix': None, 'sp500': None, 'nasdaq100': None})
    for day, close in qqq.items():
        if start <= day <= end: row(day)['qqq'] = close
    for r in raw:
        if r['index'] not in ('sp500', 'nasdaq100'): raise ValueError('Unexpected index')
        if row(r['date'])[r['index']] is not None: raise ValueError('Duplicate breadth row')
        members, eligible = int(r['members']), int(r['eligible'])
        full, low, high = [number(r[k]) for k in ('pct_full_membership', 'lower_bound_pct', 'upper_bound_pct')]
        assert 0 <= eligible <= members and members > 0
        assert low is not None and high is not None and 0 <= low <= high <= 100
        assert full is None or (eligible == members and 0 <= full <= 100)
        row(r['date'])[r['index']] = {'value': full, 'eligibleValue': number(r['pct_among_eligible']),
            'coverage': eligible / members * 100, 'eligible': eligible, 'members': members,
            'lower': low, 'upper': high, 'missing': r['missing_symbols'].split(',') if r['missing_symbols'] else []}
    with FILES['vix'].open() as f:
        for r in csv.DictReader(f):
            day = dt.datetime.strptime(r['DATE'], '%m/%d/%Y').date().isoformat()
            if start <= day <= end: row(day)['vix'] = number(r['CLOSE'])
    updates = []
    for p in (BASE / 'requests.json', ROOT / 'data/source-validation/2026-12-04/latest/validation-report.json'):
        obj = json.loads(p.read_text())
        if isinstance(obj, list): updates.extend(r['at_utc'] for r in obj if 'at_utc' in r)
        else: updates.extend(s['retrieved_at_utc'] for s in obj['sources'].values() if 'retrieved_at_utc' in s)
    return {'start': start, 'end': end, 'updatedAt': max(updates),
        'sources': [{'label': 'Alpaca SIP · QQQ 原始收盘 / 成员股拆股复权', 'url': 'https://docs.alpaca.markets/us/docs/market-data-faq'},
                    {'label': 'Cboe · VIX 日收盘', 'url': 'https://www.cboe.com/tradable_products/vix/vix_historical_data'},
                    {'label': '历史成员 · 固定版本及独立更正', 'url': 'https://github.com/thuningxu/sp500nq100'}],
        'inputHashes': {k: hashlib.sha256(p.read_bytes()).hexdigest() for k, p in FILES.items()},
        'rows': [rows[d] for d in sorted(rows)]}

def main():
    parser = argparse.ArgumentParser(); parser.add_argument('--check', action='store_true'); args = parser.parse_args()
    data = aggregate()
    assert sum(r['qqq'] is not None for r in data['rows']) == 501
    assert sum(r['sp500'] is not None for r in data['rows']) == 501
    assert sum(r['nasdaq100'] is not None for r in data['rows']) == 501
    last = next(r for r in data['rows'] if r['date'] == '2026-12-03')
    assert last['sp500']['value'] is None and last['sp500']['eligible'] == 501
    assert abs(last['nasdaq100']['value'] - 48/101*100) < 1e-9
    if args.check:
        existing = json.loads((ROOT / 'public/data/market.json').read_text())
        assert existing == data, 'Export differs from real source inputs'
        print('PASS: source parity, null preservation, coverage and date alignment')
    else:
        target = ROOT / 'public/data/market.json'; target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(',', ':')))
        print(f'Exported {len(data["rows"])} actual dates; no imputation')

if __name__ == '__main__': main()
