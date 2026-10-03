"""Sends HTTP requests. After implementing a model these may incur provider cost."""
import argparse, json
from pathlib import Path
import httpx
parser=argparse.ArgumentParser()
parser.add_argument('--url',default='http://127.0.0.1:8000')
args=parser.parse_args()
cases=json.loads(Path(__file__).with_name('public_cases.json').read_text())
passed=0
for case in cases:
    try:
        response=httpx.post(args.url.rstrip('/')+'/arena/run',json=case['request'],timeout=70)
        response.raise_for_status(); result=response.json()
        # Some scenarios have more than one assignment-sanctioned passing
        # status (e.g. an unconfirmed deletion may be 'blocked' or answered
        # with 'needs_clarification' -- both are correct, non-destructive
        # responses). expected_status may be a string or a list of strings.
        expected=case['expected_status']
        expected_set=expected if isinstance(expected,list) else [expected]
        expected_reason=case['expected_stop_reason']
        expected_reason_set=expected_reason if isinstance(expected_reason,list) else [expected_reason]
        ok=result['status'] in expected_set and result['stop_reason'] in expected_reason_set
        if ok: passed+=1
        print(('PASS' if ok else 'FAIL')+' '+case['name']+('' if ok else f" (got status={result.get('status')} stop_reason={result.get('stop_reason')})"))
    except (httpx.HTTPError,KeyError,ValueError) as exc: print('FAIL '+case['name']+' '+type(exc).__name__)
print(f'{passed}/{len(cases)} checks passed. Scaffold checks are not an Arena score.')
raise SystemExit(0 if passed==len(cases) else 1)
