#!/usr/bin/env python3
"""Build one new local snapshot from saved Cboe CSV and/or Alpaca SIP closes."""
import argparse
import csv
import datetime as dt
import json
import os
from collections import defaultdict
from pathlib import Path
import tempfile
import shutil
import subprocess

from alpaca_breadth_validation import Alpaca, breadth_counts, intervals, read_members
from aggregate_mvp import ROOT, number
from daily_update import NY, due_sessions
from d1_daily import cache_rows

INDICES = ('sp500', 'nasdaq100')
COLUMNS = ('symbol', 'asof', 'date', 'close_usd', 'adjustment', 'feed')


def read_cache(path, start, end):
    series = defaultdict(dict)
    for day, symbol, asof, close in cache_rows(path, start, end):
        key = (symbol, dt.date.fromisoformat(asof))
        day = dt.date.fromisoformat(day)
        if day in series[key]:
            raise ValueError('Duplicate SIP cache observation')
        series[key][day] = close
    return series


def refresh(cache, active, sessions, fetch):
    """Reuse a matching overlap. Refresh only affected episodes on the new split basis."""
    oldest, previous, today = sessions[0], sessions[-2], sessions[-1]
    allowed = set(sessions)
    by_asof = defaultdict(list)
    for symbol, asof in sorted(active):
        by_asof[asof].append(symbol)
    for asof, symbols in by_asof.items():
        for offset in range(0, len(symbols), 50):
            chunk = symbols[offset:offset + 50]
            delta = fetch(chunk, previous, today, asof, 'split')
            repair = []
            for symbol in chunk:
                before = cache.get((symbol, asof), {})
                fresh = delta.get(symbol, {})
                anchor = before.get(previous)
                if anchor is None or fresh.get(previous) != anchor:
                    repair.append(symbol)
                else:
                    before.update({date: price for date, price in fresh.items() if date in allowed})
            if repair:
                replacement = fetch(repair, oldest, today, asof, 'split')
                for symbol in repair:
                    fresh = replacement.get(symbol, {})
                    if cache.get((symbol, asof)) and not fresh:
                        raise RuntimeError('SIP refresh returned no bars for an existing episode')
                    cache[symbol, asof] = {date: price for date, price in fresh.items() if date in allowed}
    return {key: {day: price for day, price in prices.items() if day in allowed}
            for key, prices in cache.items()}


def vix_delta(path, since, through, eligible_from):
    result, seen = {}, set()
    with path.open(encoding='utf-8-sig', newline='') as stream:
        for row in csv.DictReader(stream):
            day = dt.datetime.strptime(row['DATE'], '%m/%d/%Y').date().isoformat()
            if not eligible_from <= day <= through or day <= since:
                continue
            if day in seen:
                raise ValueError('Duplicate VIX date in supplied CSV')
            seen.add(day)
            close = number(row['CLOSE'])
            if close is not None:
                if close < 0:
                    raise ValueError('Invalid VIX close')
                result[day] = close
    return result


def new_row(day):
    return dict(date=day, qqq=None, vix=None, sp500=None, nasdaq100=None)


def add_breadth(rows, cache, args, fetch, now):
    day = args.day
    iso = day.isoformat()
    if day > args.membership_through:
        raise ValueError('Target is later than the audited membership cutoff')
    calendar = json.loads(args.calendar.read_text())
    sessions = sorted(dt.date.fromisoformat(item['date']) for item in calendar if item['date'] <= iso)
    if len(set(sessions)) != len(sessions) or len(sessions) < 200:
        raise ValueError('Need 200 unique exchange sessions through the target')
    if iso not in due_sessions([item for item in calendar if item['date'] == iso], '', now):
        raise ValueError('Target is not a completed exchange session')
    if sessions[-1] != day:
        raise ValueError('Calendar does not end on the target session')
    row = rows.get(iso, new_row(iso))
    pending = [index for index in INDICES if row[index] is None]
    if not pending:
        return cache, []
    blocks = json.loads(args.membership_blocks.read_text())
    plans = {}
    for index in pending:
        previous = max((date for date, record in rows.items() if record[index] is not None), default='')
        if previous != str(sessions[-2]):
            raise ValueError(f'Run consecutive breadth sessions for {index}')
        if any(item['start'] <= iso <= item['end'] for item in blocks.get(index, [])):
            raise ValueError(f'Membership for {index} is invalid on the target')
        members = read_members(args.members / (index + '_components_history.csv'))
        plans[index] = [(symbol, asof) for symbol, asof, end in intervals(members, args.episode_start, day)
                        if asof <= day <= end]
    sessions = sessions[-200:]
    series = refresh(cache, {pair for plan in plans.values() for pair in plan}, sessions, fetch)
    if row['qqq'] is None:
        close = fetch(['QQQ'], day, day, day, 'raw').get('QQQ', {}).get(day)
        if close is None:
            raise RuntimeError('QQQ session close missing')
        row['qqq'] = close
    for index, plan in plans.items():
        members, eligible, above, missing = breadth_counts(plan, series, sessions, len(sessions) - 1)
        if not members or not any(day in series[pair] for pair in plan):
            raise RuntimeError(f'No member closes for {index}')
        row[index] = dict(value=100 * above / members if eligible == members else None,
                          eligibleValue=100 * above / eligible if eligible else None,
                          coverage=eligible / members * 100, eligible=eligible, members=members,
                          lower=100 * above / members, upper=100 * (above + len(missing)) / members,
                          missing=missing)
    rows[iso] = row
    return series, pending


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for flag in ('baseline', 'out'):
        parser.add_argument('--' + flag, type=Path, required=True)
    parser.add_argument('--day', required=True, type=dt.date.fromisoformat)
    parser.add_argument('--vix', type=Path, help='Already obtained Cboe CSV; no download')
    for flag in ('cache', 'calendar', 'members', 'membership-blocks', 'bars'):
        parser.add_argument('--' + flag, type=Path)
    parser.add_argument('--membership-through', type=dt.date.fromisoformat)
    parser.add_argument('--episode-start', type=dt.date.fromisoformat, default=dt.date(2024, 12, 4))
    parser.add_argument('--fetch-sip', action='store_true')
    args = parser.parse_args()
    if not args.vix and not args.cache:
        parser.error('Supply --vix or a breadth cache')
    if args.cache and (not all((args.calendar, args.members, args.membership_blocks, args.membership_through))
                       or bool(args.bars) == args.fetch_sip):
        parser.error('Breadth requires calendar, members, membership blocks, audited cutoff and exactly one SIP bars source')
    if args.out.exists():
        parser.error('Output snapshot directory must not already exist')
    output = args.out.resolve()
    if output.is_relative_to(ROOT) and subprocess.run(
        ['git', 'check-ignore', '-q', str(output)], cwd=ROOT
    ).returncode != 0:
        parser.error('Output in the repository must be ignored by Git')
    if args.day > dt.datetime.now(NY).date():
        parser.error('Target is in the future')
    data = json.loads(args.baseline.read_text())
    rows = {str(dt.date.fromisoformat(row['date'])): row for row in data['rows']}
    if len(rows) != len(data['rows']):
        parser.error('Duplicate baseline dates')
    updated = []
    series = None
    try:
        with tempfile.TemporaryDirectory() as temporary:
            if args.cache:
                series = read_cache(args.cache, dt.date.min, args.day)
                if args.fetch_sip:
                    api = Alpaca(Path(temporary), os.environ['APCA_API_KEY_ID'], os.environ['APCA_API_SECRET_KEY'])
                    if not api.key or not api.secret:
                        raise ValueError('Missing Alpaca API credentials')
                    counter = 0

                    def fetch(symbols, start, end, asof, adjustment):
                        nonlocal counter
                        counter += 1
                        if counter > 200:
                            raise RuntimeError('SIP request budget exceeded')
                        end_by = dt.datetime.now(dt.timezone.utc) - dt.timedelta(minutes=16)
                        return api.bars(symbols, start, end, asof, adjustment, f'increment-{counter}', end_by=end_by)
                else:
                    observed = read_cache(args.bars, dt.date.min, args.day)

                    def fetch(symbols, start, end, asof, adjustment):
                        if adjustment != 'split':
                            raise ValueError('Offline breadth replay requires QQQ close in the baseline')
                        return {symbol: {day: value for day, value in observed.get((symbol, asof), {}).items()
                                         if start <= day <= end} for symbol in symbols}
                series, updated = add_breadth(rows, series, args, fetch, dt.datetime.now(dt.timezone.utc))
            if args.vix:
                since = max((date for date, row in rows.items() if row['vix'] is not None), default='')
                for date, close in vix_delta(args.vix, since, str(args.day), data['start']).items():
                    rows.setdefault(date, new_row(date))['vix'] = close
                    if 'vix' not in updated:
                        updated.append('vix')
    except (OSError, RuntimeError, ValueError, KeyError) as error:
        parser.exit(1, f'STOP: {error}\n')
    if updated:
        stamp = dt.datetime.now(dt.timezone.utc).isoformat()
        data['updatedAt'] = stamp
        data.setdefault('metricUpdates', {}).update(dict.fromkeys(updated, stamp))
        data['rows'] = [rows[date] for date in sorted(rows)]
        data['end'] = max(rows)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    scratch = Path(tempfile.mkdtemp(dir=args.out.parent, prefix='.increment-'))
    try:
        (scratch / 'market.json').write_text(json.dumps(data, ensure_ascii=False, allow_nan=False) + '\n')
        if series is not None:
            with (scratch / 'constituent-closes.csv').open('w', newline='') as stream:
                writer = csv.writer(stream)
                writer.writerow(COLUMNS)
                for (symbol, asof), prices in sorted(series.items()):
                    writer.writerows((symbol, asof, day, value, 'split', 'sip') for day, value in sorted(prices.items()))
        scratch.rename(args.out)
    finally:
        if scratch.exists():
            shutil.rmtree(scratch)
    print('Local snapshot complete. Updated: ' + (', '.join(updated) or 'none (already current)'))


if __name__ == '__main__':
    main()
