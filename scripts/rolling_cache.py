#!/usr/bin/env python3
"""Create a 200-session working cache; never overwrite/delete the local archive."""
import argparse
import csv
import hashlib
import json
from pathlib import Path

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--archive',type=Path,required=True)
    p.add_argument('--sessions',type=Path,default=Path('public/data/market.json'))
    p.add_argument('--output',type=Path,default=Path('data/cache/constituent-closes.csv'))
    a=p.parse_args()
    if a.archive.resolve()==a.output.resolve(): raise SystemExit('Archive cannot be overwritten')
    digest=hashlib.sha256(a.archive.read_bytes()).hexdigest()
    dates=sorted(r['date'] for r in json.loads(a.sessions.read_text())['rows'] if r['qqq'] is not None)[-200:]
    keep=set(dates); count=0
    a.output.parent.mkdir(parents=True,exist_ok=True)
    with a.archive.open() as src, a.output.open('w',newline='') as dst:
        reader=csv.DictReader(src); writer=csv.DictWriter(dst,fieldnames=reader.fieldnames); writer.writeheader()
        for row in reader:
            if row['date'] in keep: writer.writerow(row); count+=1
    assert hashlib.sha256(a.archive.read_bytes()).hexdigest()==digest
    print(json.dumps({'sessions':len(dates),'start':dates[0],'end':dates[-1],'rows':count,'archive_sha256':digest,'archive_unchanged':True}))
if __name__=='__main__':main()
