import importlib.util
import json
from pathlib import Path
import sqlite3
import unittest
ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('importer',ROOT/'scripts/import_history.py')
m=importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
class ImportTest(unittest.TestCase):
    def test_idempotent_incremental_preserves_history(self):
        data=json.loads((ROOT/'public/data/market.json').read_text())
        db=sqlite3.connect(':memory:');db.executescript((ROOT/'migrations/0001_market.sql').read_text())
        sql=m.export(data);db.executescript(sql); before=db.total_changes
        self.assertEqual(db.execute('select count(*) from prices').fetchone()[0],516)
        self.assertEqual(db.execute('select count(*) from breadth').fetchone()[0],1002)
        db.executescript(sql);self.assertEqual(before,db.total_changes)
        delta=m.export(data,'2026-12-03');self.assertEqual(delta.count('INSERT INTO'),4)
        db.executescript(delta);self.assertEqual(before,db.total_changes)
        self.assertEqual(db.execute("select full_pct from breadth where date='2026-06-29' and index_id='nasdaq100'").fetchone()[0],None)
        with self.assertRaises(sqlite3.IntegrityError):db.execute("update breadth set full_pct=50 where eligible<members")
if __name__=='__main__':unittest.main()
