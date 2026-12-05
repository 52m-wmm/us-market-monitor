"""Exercise local progression using only recorded observations in ignored files."""
import csv
import datetime as dt
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
from local_increment import read_cache, refresh, vix_delta

BASE = ROOT / 'data/source-validation/2026-12-04/alpaca-breadth'
TARGET = '2026-12-03'


class IncrementTests(unittest.TestCase):
    def test_repair_only_episode_without_matching_overlap(self):
        sessions = [dt.date.fromisoformat(row['date']) for row in
                    json.loads((BASE / 'accepted-run/calendar-attempt0.json').read_text())][-200:]
        observations = read_cache(ROOT / 'data/cache/constituent-closes.csv', sessions[0], sessions[-1])
        asof = dt.date(2024, 12, 4)
        active = {('A', asof), ('AAPL', asof)}
        cache = {key: dict(observations[key]) for key in active}
        del cache['AAPL', asof][sessions[-2]]
        calls = []

        def fetch(symbols, start, end, asof, adjustment):
            calls.append((symbols, start, adjustment))
            return {symbol: {day: price for day, price in observations[symbol, asof].items()
                             if start <= day <= end} for symbol in symbols}

        self.assertEqual(refresh(cache, active, sessions, fetch), {key: observations[key] for key in active})
        self.assertEqual(calls, [(['A', 'AAPL'], sessions[-2], 'split'), (['AAPL'], sessions[0], 'split')])

    def test_vix_keeps_observed_non_equity_session_date(self):
        path = BASE.parent / 'latest/cboe-vix-history.csv'
        increments = vix_delta(path, '2026-11-25', '2026-11-27', '2026-11-01')
        self.assertIn('2026-11-26', increments)
        self.assertTrue(all(day <= '2026-11-27' for day in increments))

    def test_real_history_replay_and_cache_trim(self):
        source = json.loads((ROOT / 'public/data/market.json').read_text())
        target = next(row for row in source['rows'] if row['date'] == TARGET)
        baseline = json.loads(json.dumps(source))
        incomplete = next(row for row in baseline['rows'] if row['date'] == TARGET)
        incomplete.update(vix=None, sp500=None, nasdaq100=None)
        archive = BASE / 'accepted-run/constituent-closes.csv'
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            market = root / 'baseline.json'
            market.write_text(json.dumps(baseline))
            # Include older real rows so this tests the actual 200-session trim.
            cache = root / 'cache.csv'
            with archive.open() as stream, cache.open('w') as output:
                reader = csv.DictReader(stream)
                writer = csv.DictWriter(output, fieldnames=reader.fieldnames)
                writer.writeheader()
                writer.writerows(row for row in reader if '2026-02-11' <= row['date'] < TARGET)
            initial = cache.read_bytes()
            command = [sys.executable, str(ROOT / 'scripts/local_increment.py'),
                       '--day', TARGET, '--calendar', str(BASE / 'accepted-run/calendar-attempt0.json'),
                       '--members', str(BASE / 'final-members'),
                       '--membership-blocks', str(BASE / 'membership-blocks.json'),
                       '--bars', str(archive),
                       '--vix', str(BASE.parent / 'latest/cboe-vix-history.csv')]
            args = command + ['--baseline', str(market), '--cache', str(cache), '--out', str(root / 'first')]
            rejected = subprocess.run(args + ['--membership-through', '2026-12-02'], capture_output=True, text=True)
            self.assertNotEqual(rejected.returncode, 0)
            self.assertIn('audited membership cutoff', rejected.stderr)
            self.assertFalse((root / 'first').exists())
            self.assertEqual(cache.read_bytes(), initial)
            subprocess.run(args + ['--membership-through', TARGET], check=True, capture_output=True)
            first = json.loads((root / 'first/market.json').read_text())
            self.assertEqual(first['rows'], source['rows'])
            self.assertEqual(set(first['metricUpdates']), {'vix', 'sp500', 'nasdaq100'})
            self.assertEqual(first['rows'][-1], target)
            with (root / 'first/constituent-closes.csv').open() as stream:
                days = {row['date'] for row in csv.DictReader(stream)}
            self.assertEqual(len(days), 200)
            self.assertEqual((min(days), max(days)), ('2026-02-19', TARGET))
            subprocess.run(command + ['--membership-through', TARGET,
                           '--baseline', str(root / 'first/market.json'),
                           '--cache', str(root / 'first/constituent-closes.csv'),
                           '--out', str(root / 'second')], check=True, capture_output=True)
            for name in ('market.json', 'constituent-closes.csv'):
                self.assertEqual((root / 'first' / name).read_bytes(), (root / 'second' / name).read_bytes())
            self.assertEqual(cache.read_bytes(), initial)


if __name__ == '__main__':
    unittest.main()
