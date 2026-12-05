#!/usr/bin/env python3
"""Apply explicit sourced event corrections to a separate local research copy."""
import argparse
import csv
import datetime as dt
import hashlib
import json
from pathlib import Path
from alpaca_breadth_validation import read_members, members_at


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--original',type=Path,required=True)
    p.add_argument('--events',type=Path,required=True)
    p.add_argument('--out',type=Path,required=True)
    a=p.parse_args()
    if a.out.resolve()==a.original.resolve():p.error('Output must preserve the original directory')
    spec=json.loads(a.events.read_text());a.out.mkdir(parents=True,exist_ok=True);manifest={}
    for index,name in [('sp500','sp500_components_history.csv'),('nasdaq100','nasdaq100_components_history.csv')]:
        original=read_members(a.original/name);rows={day:set(syms) for day,syms in original}
        for event in spec['events']:
            if event['index']!=index:continue
            if not event.get('source'):raise ValueError('Every correction needs a source')
            day=dt.date.fromisoformat(event['date'])
            if day not in rows:rows[day]=set(members_at(sorted(rows.items()),day))
            until=dt.date.fromisoformat(event['until']) if event.get('until') else dt.date.max
            for date,syms in rows.items():
                if day<=date<=until:
                    if event['kind']=='rename':
                        if event['removed'][0] in syms:
                            syms.remove(event['removed'][0]);syms.add(event['added'][0])
                    else:
                        syms.difference_update(event['removed']);syms.update(event['added'])
        target=a.out/name
        with target.open('w',newline='') as f:
            w=csv.writer(f);w.writerow(['date','tickers'])
            w.writerows((str(day),','.join(sorted(syms))) for day,syms in sorted(rows.items()))
        manifest[index]={'original_sha256':hashlib.sha256((a.original/name).read_bytes()).hexdigest(),
            'candidate_sha256':hashlib.sha256(target.read_bytes()).hexdigest(),'snapshots':len(rows)}
    manifest['status']='research candidates; explicit corrections do not certify complete history or licensing'
    (a.out/'preparation-report.json').write_text(json.dumps(manifest,indent=2)+'\n')
    print(json.dumps(manifest,indent=2))


if __name__=='__main__':main()
