import contextlib
import io
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
from d1_daily import bootstrap_metric, D1, READ_CEILING, WRITE_CEILING


class LocalD1:
    def __init__(self):
        self.conn = sqlite3.connect(':memory:')
        self.conn.row_factory = sqlite3.Row
        for path in sorted((ROOT / 'migrations').glob('*.sql')):
            self.conn.executescript(path.read_text())

    def batch(self, statements, **_):
        with self.conn:
            return [{'results': [dict(row) for row in self.conn.execute(sql, params)]}
                    for sql, params in statements]


class RemoteAdapterTests(unittest.TestCase):
    def test_independent_history_import_and_replay(self):
        db = LocalD1()
        path = ROOT / 'public/data/market.json'
        data = json.loads(path.read_text())
        select = db.conn.execute
        with contextlib.redirect_stdout(io.StringIO()):
            bootstrap_metric(db, path, 'vix')
            self.assertEqual(select('SELECT COUNT(qqq) FROM prices').fetchone()[0], 0)
            self.assertEqual(select('SELECT COUNT(*) FROM breadth').fetchone()[0], 0)
            for metric in ('qqq', 'sp500', 'nasdaq100'):
                bootstrap_metric(db, path, metric)
            self.assertEqual(select('SELECT COUNT(*) FROM metric_updates').fetchone()[0], 4)
            for metric in ('qqq', 'vix'):
                expected = sum(row[metric] is not None for row in data['rows'])
                self.assertEqual(select(f'SELECT COUNT({metric}) FROM prices').fetchone()[0], expected)
            for metric in ('sp500', 'nasdaq100'):
                expected = sum(row[metric] is not None for row in data['rows'])
                self.assertEqual(select('SELECT COUNT(*) FROM breadth WHERE index_id=?', (metric,)).fetchone()[0], expected)
            before = db.conn.total_changes
            for metric in ('vix', 'qqq', 'sp500', 'nasdaq100'):
                bootstrap_metric(db, path, metric)
            self.assertEqual(db.conn.total_changes, before)

    def test_unapproved_import_rejected_before_input_or_credentials(self):
        proc = subprocess.run([sys.executable, str(ROOT / 'scripts/d1_daily.py'),
                               '--history', '/does-not-exist', '--metric', 'vix'],
                              capture_output=True, text=True)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn('selected history permission unresolved', proc.stderr)

    def test_read_and_write_budget_stop_before_query(self):
        for reads, writes in [(2, 0), (0, 2)]:
            db = object.__new__(D1)
            db.account = 'test'
            db.path = '/test'
            db.initial_usage = None
            db.read = db.written = 0
            def request(path, _payload):
                self.assertEqual(path, '/graphql')
                totals = dict(rowsRead=READ_CEILING - 1, rowsWritten=WRITE_CEILING - 1)
                return {'data': {'viewer': {'accounts': [{'d1AnalyticsAdaptiveGroups': [{'sum': totals}]}]}}}
            db.request = request
            with self.assertRaisesRegex(RuntimeError, 'shared quota'):
                db.batch([], reads=reads, writes=writes)


if __name__ == '__main__':
    unittest.main()
