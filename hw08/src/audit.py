from check import spans
from pathlib import Path
import urllib.request,urllib.error,json
d=Path('evidence')
start,end=(d/'window.txt').read_text().splitlines()
import re
a,b=re.search(r"Окно (.{8})–(.{8}) UTC",(d/"after.txt").read_text()).groups()
start,end=start[:11]+a,end[:11]+b
rows=[json.loads(l) for l in (d/'window.jsonl').read_text().splitlines() if l.startswith('{')]
visits=sorted([l for l in rows if l['service']=='frontend' and l['message'].startswith('POST /checkout ') and start[:19]<=l['time'][:19]<end[:19]],key=lambda l:l['time'])
out=d/'audit'
out.mkdir(exist_ok=True)
report=[]
chosen=set()
for v in visits:
    tid=v['trace_id']
    status=v['message'].split()[-1]
    group='502' if status=='502' else 'slow' if v['duration_ms']>1000 else '201'
    try:
        raw=urllib.request.urlopen('http://127.0.0.1:20786/api/v3/traces/'+tid).read()
    except urllib.error.HTTPError as e:
        if e.code!=404:raise
        raw=None
    count=0
    if raw and b'resourceSpans' in raw:
        f=out/(tid+'.json')
        f.write_bytes(raw)
        ss=spans(f)
        count=len(ss)
        assert count==(12 if group=='502' else 13)
        assert len({s['svc'] for s in ss})==5
        assert all(s['traceId']==tid for s in ss)
        assert any(s.get('parentSpanId')==q['spanId'] for s in ss for q in ss if s['svc']=='payments' and q['svc']=='orders' and q['name']=='POST /charge')
    else:
        assert group=='201',tid
        group='dropped'
    if group not in chosen:
        chosen.add(group)
        path=d/'after'/group
        if count:path.with_suffix('.json').write_bytes(raw)
        path.with_suffix('.jsonl').write_text(''.join(json.dumps(l,ensure_ascii=False)+'\n' for l in sorted(rows,key=lambda l:l['time']) if l.get('trace_id')==tid))
    report.append(f"{v['time']} {tid} {status} {v['duration_ms']} {group} {count}")
(d/'audit.txt').write_text('UTC trace_id HTTP duration_ms group spans\n'+'\n'.join(report)+'\n')
from collections import Counter
print(Counter(l.split()[-2] for l in report))
