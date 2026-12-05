"""Boundary fixtures are test inputs only. Market rows come from actual history."""
import copy
import datetime as dt
import json
from pathlib import Path
import sqlite3
import sys
import unittest
import urllib.error
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
import daily_update as job
import import_history
UTC=dt.timezone.utc

class DailyTests(unittest.TestCase):
    def test_calendar_dst_early_close_weekend_and_holiday(self):
        calendar=json.loads((ROOT/'data/source-validation/2026-12-04/alpaca-breadth/accepted-run/calendar-attempt0.json').read_text())
        for day,close_utc in [('2026-03-06',21),('2026-03-09',20),('2026-11-02',21)]:
            record=next(r for r in calendar if r['date']==day)
            date=dt.date.fromisoformat(day)
            at=dt.datetime.combine(date,dt.time(close_utc,59),UTC)
            self.assertEqual(job.due_sessions([record],'2020-01-01',at),[])
            self.assertEqual(job.due_sessions([record],'2020-01-01',at+dt.timedelta(minutes=1)),[day])
        # Saved real exchange calendar includes the Thanksgiving Friday early close.
        early=next(r for r in calendar if r['date']=='2026-11-27')
        self.assertEqual(early['close'],'13:00')
        self.assertEqual(job.due_sessions([early],'2026-11-26',dt.datetime(2026,11,27,19,tzinfo=UTC)),['2026-11-27'])
        days=job.due_sessions(calendar,'2026-11-25',dt.datetime(2026,11,29,12,tzinfo=UTC))
        self.assertEqual(days,['2026-11-27'])
    def test_retries_are_bounded_and_auth_is_not_retried(self):
        attempts=[]; delays=[]
        def operation():
            attempts.append(1)
            if len(attempts)<3: raise urllib.error.HTTPError('https://example.invalid',503,'',{},None)
            return 'ok'
        self.assertEqual(job.retry_transient(operation,delays.append),'ok')
        self.assertEqual(delays,[1,2])
        attempts=[]
        def unauthorized():
            attempts.append(1);raise urllib.error.HTTPError('https://example.invalid',403,'',{},None)
        with self.assertRaises(urllib.error.HTTPError):job.retry_transient(unauthorized,delays.append)
        self.assertEqual(len(attempts),1)
        with self.assertRaises(urllib.error.HTTPError):job.retry_transient(lambda: (_ for _ in ()).throw(urllib.error.HTTPError('https://example.invalid',429,'',{'Retry-After':'3600'},None)),delays.append)
    def test_permission_gate_and_real_day_atomic_idempotent_publish(self):
        source=json.loads((ROOT/'public/data/market.json').read_text())
        row=next(r for r in source['rows'] if r['date']=='2026-12-03')
        db=sqlite3.connect(':memory:')
        for migration in sorted((ROOT/'migrations').glob('*.sql')):db.executescript(migration.read_text())
        db.executescript(import_history.export(source))
        policy=json.loads((ROOT/'config/update-sources.json').read_text())
        before=db.total_changes
        with self.assertRaises(PermissionError):job.publish_day(db,row,'2026-12-05T00:00:00Z',policy)
        self.assertEqual(before,db.total_changes)
        # Test-only approval flags cannot alter on-disk permissions.
        policy={k:{'enabled':True,'personal_auto':'confirmed','private_cloud':'confirmed'} for k in job.METRICS}
        self.assertTrue(job.publish_day(db,row,'2026-12-05T00:00:00Z',policy))
        changes=db.total_changes
        self.assertFalse(job.publish_day(db,row,'2026-12-05T01:00:00Z',policy))
        self.assertEqual(changes,db.total_changes)
        self.assertEqual(db.execute('SELECT succeeded_at FROM update_runs').fetchone()[0],'2026-12-05T00:00:00Z')
        self.assertIsNone(db.execute("SELECT full_pct FROM breadth WHERE index_id='sp500' AND date='2026-12-03'").fetchone()[0])
        failed=copy.deepcopy(row);failed['vix']=None
        with self.assertRaises(ValueError):job.publish_day(db,failed,'2026-12-05T02:00:00Z',policy)
        self.assertEqual(changes,db.total_changes)
    def test_rollback_does_not_advance_success_or_write_partial_data(self):
        source=json.loads((ROOT/'public/data/market.json').read_text());row=source['rows'][-1]
        source['rows']=[r for r in source['rows'] if r['date']<row['date']];source['end']='2026-12-02'
        db=sqlite3.connect(':memory:')
        for migration in sorted((ROOT/'migrations').glob('*.sql')):db.executescript(migration.read_text())
        db.executescript(import_history.export(source))
        metadata=db.execute('select metadata_json from dataset').fetchone()
        db.execute("CREATE TRIGGER fail_metadata BEFORE UPDATE ON dataset BEGIN SELECT RAISE(ABORT,'test failure'); END")
        policy={k:{'enabled':True,'personal_auto':'confirmed','private_cloud':'confirmed'} for k in job.METRICS}
        with self.assertRaises(sqlite3.IntegrityError):job.publish_day(db,row,'2026-12-05T00:00:00Z',policy)
        self.assertEqual(db.execute('select count(*) from update_runs').fetchone()[0],0)
        self.assertEqual(db.execute('select count(*) from prices where date=?',(row['date'],)).fetchone()[0],0)
        self.assertEqual(db.execute('select count(*) from breadth where date=?',(row['date'],)).fetchone()[0],0)
        self.assertEqual(db.execute('select metadata_json from dataset').fetchone(),metadata)

    def test_runner_retries_then_publishes_real_day_once_and_policy_stops_fetch(self):
        source=json.loads((ROOT/'public/data/market.json').read_text())
        row=next(r for r in source['rows'] if r['date']=='2026-12-03')
        source['rows']=[r for r in source['rows'] if r['date']<'2026-12-03'];source['end']='2026-12-02'
        db=sqlite3.connect(':memory:')
        for migration in sorted((ROOT/'migrations').glob('*.sql')):db.executescript(migration.read_text())
        db.executescript(import_history.export(source))
        calendar=json.loads((ROOT/'data/source-validation/2026-12-04/alpaca-breadth/accepted-run/calendar-attempt0.json').read_text())
        now=dt.datetime(2026,12,4,1,tzinfo=UTC);calls=[]
        def fetch_day(day):
            calls.append(day)
            if len(calls)==1:raise urllib.error.HTTPError('https://example.invalid',503,'',{},None)
            return row
        blocked=json.loads((ROOT/'config/update-sources.json').read_text())
        self.assertEqual(job.run_daily(db,blocked,calendar,fetch_day,now)['status'],'blocked')
        self.assertEqual(calls,[])
        policy={k:{'enabled':True,'personal_auto':'confirmed','private_cloud':'confirmed'} for k in job.METRICS}
        self.assertEqual(job.run_daily(db,policy,calendar,fetch_day,now,sleep=lambda _:None)['published'],['2026-12-03'])
        self.assertEqual(db.execute('select attempts from update_runs').fetchone()[0],2)
        self.assertEqual(job.run_daily(db,policy,calendar,fetch_day,now)['status'],'nothing_due')
        self.assertEqual(len(calls),2)

if __name__=='__main__':unittest.main()
