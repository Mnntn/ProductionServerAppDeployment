from pathlib import Path
import json,sys
def spans(file):
    rows=[]
    for line in Path(file).read_text().splitlines():
        for r in json.loads(line)['result']['resourceSpans']:
            svc=next(t['value']['stringValue'] for t in r['resource']['attributes'] if t['key']=='service.name')
            for scope in r['scopeSpans']:
                for s in scope['spans']:
                    rows.append(dict(s,svc=svc,a=int(s['startTimeUnixNano']),b=int(s['endTimeUnixNano'])))
    return sorted(rows,key=lambda s:s['a'])
if __name__=='__main__':
    for name in sys.argv[1:]:
        ss=spans(name)
        root=ss[0]
        print(name,root['traceId'],len(ss),len(set(s['svc'] for s in ss)))
        assert len({s['traceId'] for s in ss})==1
        assert not root.get('parentSpanId')
        for s in ss[1:]:
            assert s['parentSpanId'] in {a['spanId'] for a in ss}
        cat=[s for s in ss if s['name'].startswith('GET /products') and s['kind']==3]
        print('catalog',len(cat),sum(s['b']-s['a'] for s in cat)/1e6)
        for s in ss:
            if s==root or (s['kind']==3 and s['svc'] in ('orders','frontend')):
                print(s['svc'],s['name'],round((s['a']-root['a'])/1e6,2),round((s['b']-root['a'])/1e6,2))
