#!/usr/bin/env python3
"""Fail without printing secret values. Inspect local tracked/staged files and dist."""
from pathlib import Path
import re
import subprocess
ROOT=Path(__file__).resolve().parents[1]
tracked=subprocess.check_output(['git','ls-files','--cached','--others','--exclude-standard','-z'],cwd=ROOT).decode().split('\0')
for name in filter(None,tracked):
    if name == ".env.example": continue
    assert not (name.startswith(('data/','dist/','.wrangler/')) or Path(name).name.startswith(('.env','.dev.vars'))), 'Forbidden tracked file'
secrets=[]
for path in [*ROOT.glob('.env*'), *ROOT.glob('.dev.vars*')]:
    if path.name == ".env.example" or not path.exists(): continue
    for line in path.read_text().splitlines():
        key,sep,value=line.partition('=')
        if sep and re.search(r'(SECRET|API_KEY|TOKEN|PASSWORD)',key):
            value=value.strip().strip('\"\'')
            if len(value)>=8: secrets.append(value.encode())
files=list((ROOT/'dist').rglob('*'))+list((ROOT/'src').rglob('*'))+list((ROOT/'worker').rglob('*'))+list((ROOT/'.local/worker-build').rglob('*'))+[ROOT/name for name in filter(None,tracked)]
for f in files:
    if f.is_file():
        raw=f.read_bytes()
        assert all(s not in raw for s in secrets), 'Credential bytes found in source/build'
for f in (ROOT/'dist').rglob('*'):
    if f.is_file(): assert f.suffix in ('.html','.js','.css','.svg','.ico','.png'), 'Unexpected build asset'
assert not (ROOT/'dist/data').exists(), 'Market file must not ship as a static asset'
for name in ['.env','.dev.vars','data/source-validation/probe.csv','data/cache/probe.csv','data/import/probe.sql','.wrangler/state/probe','dist/probe','public/data/market.json']:
    assert subprocess.run(['git','check-ignore','-q',name],cwd=ROOT).returncode==0, 'Ignore rule missing'
print(f'PASS: {len(list(filter(None,tracked)))} tracked/unignored candidate files inspected; credential bytes absent; raw/provider data excluded; API-only build')
