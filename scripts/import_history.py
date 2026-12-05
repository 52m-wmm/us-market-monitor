#!/usr/bin/env python3
"""Validate real aggregate input and emit idempotent D1 SQL. Execute locally only."""
import argparse
import datetime as dt
import json
import math
import os
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]
def literal(value):
    if value is None: return 'NULL'
    if isinstance(value, (float, int)):
        if not math.isfinite(value): raise ValueError('Non-finite number')
        return repr(value)
    return "'" + str(value).replace("'", "''") + "'"
def upsert(table, cols, values, keys):
    changed = [c for c in cols if c not in keys]
    return f"INSERT INTO {table} ({','.join(cols)}) VALUES ({','.join(map(literal, values))}) ON CONFLICT({','.join(keys)}) DO UPDATE SET " + ','.join(f'{c}=excluded.{c}' for c in changed) + ' WHERE ' + ' OR '.join(f'{table}.{c} IS NOT excluded.{c}' for c in changed) + ';'
def export(data, since=None):
    statements, dates = [], set()
    for r in data['rows']:
        day = r['date']; dt.date.fromisoformat(day)
        if day in dates: raise ValueError('Duplicate date')
        dates.add(day)
        if since and day < since: continue
        statements.append(upsert('prices', ['date','qqq','vix'], [day,r['qqq'],r['vix']], ['date']))
        for index in ('sp500', 'nasdaq100'):
            b = r[index]
            if b is None: continue
            assert 0 <= b['eligible'] <= b['members'] and b['members'] > 0
            assert b['value'] is None or b['eligible'] == b['members']
            assert abs(b['coverage'] - b['eligible']/b['members']*100) < 1e-8
            statements.append(upsert('breadth', ['date','index_id','full_pct','eligible_pct','coverage','eligible','members','lower_pct','upper_pct','missing_json'],
                [day,index,b['value'],b['eligibleValue'],b['coverage'],b['eligible'],b['members'],b['lower'],b['upper'],json.dumps(b['missing'],separators=(',',':'))], ['date','index_id']))
    # Metadata is published last. Retry a failed import with the same input.
    metadata = {k:v for k,v in data.items() if k != 'rows'}
    statements.append(upsert('dataset', ['id','metadata_json'], [1,json.dumps(metadata,ensure_ascii=False,separators=(',',':'),allow_nan=False)], ['id']))
    return '\n'.join(statements)+'\n'
def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--input',type=Path,default=ROOT/'public/data/market.json')
    p.add_argument('--since',type=dt.date.fromisoformat)
    p.add_argument('--output',type=Path,default=ROOT/'data/import/history.sql')
    p.add_argument('--local',action='store_true',help='Execute only against local Wrangler D1')
    args=p.parse_args(); data=json.loads(args.input.read_text())
    sql=export(data,args.since.isoformat() if args.since else None)
    # Local budget gate, conservative upper bound including PK/index writes.
    writes=sql.count('INSERT INTO')*3
    if writes > 10000: raise SystemExit('STOP: import exceeds 10000-write per-run safety budget')
    args.output.parent.mkdir(parents=True,exist_ok=True); args.output.write_text(sql)
    print(f'Prepared {sql.count("INSERT INTO")} idempotent statements; write bound {writes}; source untouched')
    if args.local:
        subprocess.run([str(ROOT/'node_modules/.bin/wrangler'),'d1','execute','us-market-monitor','--local','--file',str(args.output)],cwd=ROOT,env={**os.environ, 'CLOUDFLARE_LOAD_DEV_VARS_FROM_DOT_ENV':'false'},check=True,stdout=subprocess.DEVNULL)
        print('Imported into LOCAL D1 only')
if __name__=='__main__':
    try: main()
    except (Exception, SystemExit) as error:
        if isinstance(error, SystemExit) and error.code in (None, 0): raise
        log=ROOT/'.local/errors.jsonl';log.parent.mkdir(exist_ok=True)
        with log.open('a') as f: f.write(json.dumps({'at':dt.datetime.now(dt.timezone.utc).isoformat(),'event':'import_stopped','reason':type(error).__name__,'action':'no_retry_no_upgrade'})+'\n')
        raise
