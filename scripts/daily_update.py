#!/usr/bin/env python3
"""Daily publication core. Permission-gated; never enables or deploys a scheduler."""
import argparse
import datetime as dt
import email.utils
import json
import math
from pathlib import Path
import sqlite3
import time
import urllib.error
from zoneinfo import ZoneInfo
from import_history import upsert

ROOT = Path(__file__).resolve().parents[1]
METRICS = ('qqq', 'vix', 'nasdaq100', 'sp500')
NY = ZoneInfo('America/New_York')

def permission_blocks(policy):
    # enabled alone cannot override unresolved provider rights.
    return [key for key in METRICS if not policy.get(key, {}).get('enabled')
            or policy[key].get('personal_auto') not in ('confirmed', 'supported')
            or policy[key].get('private_cloud') != 'confirmed']

def due_sessions(calendar, watermark, now):
    """Authoritative calendar dates only, with actual close +60min and ET DST."""
    if now.tzinfo is None:
        raise ValueError('A timezone-aware timestamp is required')
    seen, due = set(), []
    for session in calendar:
        day = dt.date.fromisoformat(session['date'])
        if day in seen:
            raise ValueError('Duplicate calendar date')
        seen.add(day)
        close = dt.datetime.combine(day, dt.time.fromisoformat(session['close']), NY)
        if str(day) > watermark and now >= close + dt.timedelta(hours=1):
            due.append(str(day))
    return sorted(due)

def retry_transient(operation, sleep=time.sleep, now=lambda: dt.datetime.now(dt.timezone.utc)):
    """Max three attempts; never retry auth/quota exhaustion or malformed data."""
    for attempt in range(3):
        try:
            return operation()
        except urllib.error.HTTPError as error:
            if error.code not in (429, 500, 502, 503, 504) or attempt == 2:
                raise
            delay = 2 ** attempt
            retry_after = error.headers.get('Retry-After') if error.headers else None
            if retry_after:
                try:
                    delay = max(delay, float(retry_after))
                except ValueError:
                    until = email.utils.parsedate_to_datetime(retry_after)
                    delay = max(delay, (until - now()).total_seconds())
            # Long rate-limit waits require a later run, not an unbounded task.
            if delay > 60:
                raise
            sleep(delay)
        except (TimeoutError, urllib.error.URLError):
            if attempt == 2:
                raise
            sleep(2 ** attempt)

def validate_day(row):
    dt.date.fromisoformat(row['date'])
    if any(row.get(key) is None for key in METRICS):
        raise ValueError('All four indicators must be acquired before publishing')
    if not math.isfinite(row['qqq']) or row['qqq'] <= 0 or not math.isfinite(row['vix']) or row['vix'] < 0:
        raise ValueError('Invalid observed close')
    for key in ('nasdaq100', 'sp500'):
        b = row[key]
        if not (isinstance(b['members'], int) and isinstance(b['eligible'], int) and 0 <= b['eligible'] <= b['members'] and b['members'] > 0):
            raise ValueError('Invalid counts')
        if b['value'] is not None and b['eligible'] != b['members']:
            raise ValueError('Incomplete membership cannot have a full value')
        for name in ('coverage', 'eligibleValue', 'lower', 'upper', 'value'):
            value = b[name]
            if value is not None and (not math.isfinite(value) or not 0 <= value <= 100):
                raise ValueError('Invalid breadth value')
        if b['lower'] is None or b['upper'] is None or b['lower'] > b['upper']:
            raise ValueError('Invalid bounds')
        if abs(b['coverage'] - b['eligible']/b['members']*100) > 1e-8:
            raise ValueError('Coverage mismatch')
        if not isinstance(b['missing'], list):
            raise ValueError('Missing members must be preserved')

def publish_day(db, row, succeeded_at, policy):
    """Local SQLite acceptance target. No remote/cloud write command is exposed."""
    if permission_blocks(policy):
        raise PermissionError('Unresolved source permissions')
    validate_day(row)
    day = row['date']
    # Serialize concurrent publishers and commit observations + success together.
    db.execute('BEGIN IMMEDIATE')
    try:
        receipt = db.execute('SELECT status FROM update_runs WHERE market_date=?', (day,)).fetchone()
        if receipt and receipt[0] == 'succeeded':
            db.rollback()
            return False
        stored = db.execute('SELECT metadata_json FROM dataset WHERE id=1').fetchone()
        if not stored:
            raise ValueError('Import verified historical baseline first')
        metadata = json.loads(stored[0])
        db.execute(upsert('prices', ['date', 'qqq', 'vix'], [day, row['qqq'], row['vix']], ['date']))
        for key in ('nasdaq100', 'sp500'):
            b = row[key]
            db.execute(upsert('breadth', ['date','index_id','full_pct','eligible_pct','coverage','eligible','members','lower_pct','upper_pct','missing_json'],
                [day,key,b['value'],b['eligibleValue'],b['coverage'],b['eligible'],b['members'],b['lower'],b['upper'],json.dumps(b['missing'],separators=(',', ':'))], ['date','index_id']))
        metadata['end'] = max(metadata['end'], day)
        metadata['updatedAt'] = succeeded_at
        db.execute('UPDATE dataset SET metadata_json=? WHERE id=1', (json.dumps(metadata, ensure_ascii=False, allow_nan=False),))
        db.execute("INSERT INTO update_runs(market_date,status,attempts,succeeded_at) VALUES(?,'succeeded',1,?) ON CONFLICT(market_date) DO UPDATE SET status='succeeded',succeeded_at=excluded.succeeded_at,error_code=NULL,next_retry_at=NULL,lease_until=NULL", (day,succeeded_at))
        db.commit()
        return True
    except BaseException:
        db.rollback()
        raise

def run_daily(db, policy, calendar, fetch_day, now, sleep=time.sleep):
    """Run sequential missing sessions; fetch_day must return validated real data.

    The provider collector is deliberately not wired while its rights are unresolved.
    SQLite is the local acceptance target, not a substitute for a remote D1 test.
    """
    blocks = permission_blocks(policy)
    if blocks:
        return {'status': 'blocked', 'metrics': blocks, 'published': []}
    watermark = db.execute('SELECT MAX(date) FROM prices WHERE qqq IS NOT NULL').fetchone()[0]
    if watermark is None:
        raise ValueError('Import verified history first')
    days = due_sessions(calendar, watermark, now)
    if len(days) > 5:
        raise ValueError('Backlog exceeds five-session safety budget')
    published = []
    for day in days:
        stamp = now.astimezone(dt.timezone.utc).isoformat()
        lease = (now + dt.timedelta(minutes=15)).astimezone(dt.timezone.utc).isoformat()
        claim = db.execute("""INSERT INTO update_runs(market_date,status,attempts,lease_until)
          VALUES(?,'running',0,?) ON CONFLICT(market_date) DO UPDATE SET
          status='running',lease_until=excluded.lease_until
          WHERE update_runs.status IN ('failed','blocked') AND update_runs.attempts<3
             OR update_runs.status='running' AND update_runs.lease_until<? AND update_runs.attempts<3
          RETURNING market_date""", (day,lease,stamp)).fetchone()
        db.commit()
        if not claim:
            return {'status':'busy_or_retry_exhausted','published':published}
        def acquire():
            tries = db.execute('SELECT attempts FROM update_runs WHERE market_date=?',(day,)).fetchone()[0]
            if tries >= 3:
                raise ValueError('Daily retry budget exhausted')
            db.execute('UPDATE update_runs SET attempts=attempts+1 WHERE market_date=?',(day,)); db.commit()
            row = fetch_day(day)
            if row.get('date') != day:
                raise ValueError('Provider returned the wrong market date')
            return row
        try:
            row = retry_transient(acquire, sleep=sleep, now=lambda: now)
            if publish_day(db,row,dt.datetime.now(dt.timezone.utc).isoformat(),policy):
                published.append(day)
        except Exception as error:
            # No response body, credentials, or raw supplier exception text is logged.
            code = 'http_' + str(error.code) if isinstance(error, urllib.error.HTTPError) else type(error).__name__
            db.execute("UPDATE update_runs SET status='failed',lease_until=NULL,next_retry_at=NULL,error_code=? WHERE market_date=?",(code,day));db.commit()
            return {'status':'failed','date':day,'error_code':code,'published':published}
    return {'status':'succeeded' if published else 'nothing_due','published':published}

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--calendar', type=Path, default=ROOT/'data/source-validation/2026-12-04/alpaca-breadth/accepted-run/calendar-attempt0.json')
    p.add_argument('--policy', type=Path, default=ROOT/'config/update-sources.json')
    p.add_argument('--baseline', type=Path, default=ROOT/'public/data/market.json')
    args = p.parse_args()
    baseline = json.loads(args.baseline.read_text())
    watermark = max(r['date'] for r in baseline['rows'] if r['qqq'] is not None)
    blocks = permission_blocks(json.loads(args.policy.read_text()))
    report = {'at': dt.datetime.now(dt.timezone.utc).isoformat(), 'status': 'blocked', 'blocked_metrics': blocks,
              'history_through': watermark, 'scheduler_enabled': False, 'cloud_writes': 0,
              'reason': 'source_permissions_unresolved' if blocks else 'live_collector_and_remote_target_not_verified'}
    # This saved calendar is bounded audit evidence, never called a live calendar.
    calendar = json.loads(args.calendar.read_text())
    report['saved_calendar_through'] = max(s['date'] for s in calendar)
    log = ROOT/'.local/update-status.json'; log.parent.mkdir(exist_ok=True)
    log.write_text(json.dumps(report, indent=2))
    with (ROOT/'.local/update-errors.jsonl').open('a') as f:
        f.write(json.dumps(report)+'\n')
    print(json.dumps(report, ensure_ascii=False))
    return 2

if __name__ == '__main__':
    raise SystemExit(main())
