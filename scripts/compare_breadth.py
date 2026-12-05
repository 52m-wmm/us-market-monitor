#!/usr/bin/env python3
"""Compare actual calculated breadth with date-matched public observations."""
import argparse
import csv
import json
import math
from pathlib import Path


def summarize(errors):
    if not errors:
        return {'samples': 0, 'mae_pp': None, 'bias_pp': None, 'rmse_pp': None, 'max_abs_pp': None}
    return dict(samples=len(errors), mae_pp=math.fsum(abs(x) for x in errors)/len(errors),
        bias_pp=math.fsum(errors)/len(errors), rmse_pp=math.sqrt(math.fsum(x*x for x in errors)/len(errors)),
        max_abs_pp=max(abs(x) for x in errors))


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--breadth',type=Path,required=True)
    p.add_argument('--reference',type=Path,required=True)
    p.add_argument('--out',type=Path,required=True)
    a=p.parse_args();a.out.mkdir(parents=True,exist_ok=True)
    with a.breadth.open() as f: computed={(r['index'],r['date']):r for r in csv.DictReader(f)}
    with a.reference.open() as f: references=list(csv.DictReader(f))
    differences=[]; errors={}; excluded=[]; partial=[]; partial_errors={}
    for ref in references:
        key=(ref['index'],ref['date']);row=computed.get(key)
        if not row or row.get('pct_full_membership','')=='':
            excluded.append(dict(index=key[0],date=key[1],reason=row['status'] if row else 'no calculated date'))
            if row and row['pct_among_eligible'] and row['status']=='price_gaps':
                expected=float(ref['reference_pct']);value=float(row['pct_among_eligible'])
                lower=float(row['lower_bound_pct']);upper=float(row['upper_bound_pct'])
                partial_errors.setdefault(key[0],[]).append(value-expected)
                partial.append(dict(index=key[0],date=key[1],eligible_pct=value,
                    reference_pct=expected,eligible_only_error_pp=value-expected,
                    full_pct_lower=lower,full_pct_upper=upper,
                    full_error_lower_pp=lower-expected,full_error_upper_pp=upper-expected,
                    reference_within_bounds=lower<=expected<=upper,missing=row['missing_symbols']))
            continue
        value=float(row['pct_full_membership']); expected=float(ref['reference_pct'])
        if not (math.isfinite(value) and math.isfinite(expected) and 0<=expected<=100):
            raise ValueError('Invalid comparison value')
        delta=value-expected;errors.setdefault(key[0],[]).append(delta)
        differences.append(dict(index=key[0],date=key[1],calculated_pct=value,reference_pct=expected,
            error_pp=delta,source=ref['source'],status=row['status']))
    if differences:
        with (a.out/'differences.csv').open('w',newline='') as f:
            w=csv.DictWriter(f,fieldnames=list(differences[0]));w.writeheader();w.writerows(differences)
    result={'per_index':{idx:summarize(errors.get(idx,[])) for idx in sorted({r['index'] for r in references})},
        'eligible_subset_diagnostics': {idx:summarize(values) for idx,values in partial_errors.items()},
        'partial_samples':partial,
        'excluded':excluded,'note':'Research candidate comparison; small samples do not certify membership history or vendor methodology.'}
    (a.out/'comparison-report.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result,indent=2))


if __name__=='__main__':
    assert summarize([])['mae_pp'] is None
    assert summarize([1,-1])['mae_pp']==1 and summarize([1,-1])['bias_pp']==0
    main()
