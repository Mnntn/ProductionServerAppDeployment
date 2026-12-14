"""Проверка сохранённых ответов и трасс без запущенного стенда."""
from check import spans
from pathlib import Path
from collections import Counter
import json
from statistics import median

d = Path("evidence")
for u,n in zip(("u01","u10","u20"),(1,6,16)):
    for i in range(1,4):
        a,b = [json.loads((d/stage/f"{u}-{i}.json").read_text()) for stage in ("before","after")]
        assert len(a["items"]) == n
        assert all(a[k]==b[k] for k in ("user","items","total"))
    for stage,expected in (("before",7+3*n),("after",10)):
        times = [float(l.split()[1]) for l in (d/stage/"curl.txt").read_text().splitlines() if l.startswith(u)]
        ss = spans(d/stage/f"{u}.json")
        assert len(ss)==expected and len({s['traceId'] for s in ss})==1
        calls=[s for s in ss if s["svc"]=="frontend" and s["kind"]==3]
        assert all(s["parentSpanId"]==ss[0]["spanId"] for s in calls)
        if stage=="after":
            a,b=calls[-2:]
            assert min(a["b"],b["b"])>max(a["a"],b["a"])
        print(stage,u,median(times),len(ss))
groups=Counter()
lines=(d/"audit.txt").read_text().splitlines()[1:]
logs=[json.loads(l) for l in (d/"window.jsonl").read_text().splitlines() if l.startswith("{")]
for line in lines:
    t,tid,status,ms,group,count=line.split()
    assert any(l.get("trace_id")==tid and l["message"]=="POST /checkout "+status and l["time"]==t for l in logs)
    groups[group]+=1
    if group=="dropped":
        assert status=="201" and int(ms)<1000 and count=="0"
        continue
    ss=spans(d/"audit"/(tid+".json"))
    assert len(ss)==int(count)==(12 if status=="502" else 13)
    assert {s["traceId"] for s in ss}=={tid}
    assert len({s["svc"] for s in ss})==5
    assert {s["parentSpanId"] for s in ss[1:]} <= {s["spanId"] for s in ss}
    assert any(s["name"]=="INSERT orders" for s in ss)==(status=="201")
    if status=="502":
        assert any("503" in s["status"].get("message","") for s in ss)
assert groups=={"502":10,"slow":8,"201":5,"dropped":48}
print(groups)
