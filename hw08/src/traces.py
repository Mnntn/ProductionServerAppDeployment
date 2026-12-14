import sys,json,urllib.request, pathlib
folder=pathlib.Path('evidence')/sys.argv[1]
logs=[json.loads(l) for l in (folder/'services.jsonl').read_text().splitlines() if l.startswith('{')]
from datetime import datetime,timezone
logs=[l for l in logs if (datetime.now(timezone.utc)-datetime.fromisoformat(l["time"].replace("Z","+00:00"))).total_seconds()>3]
def save(name,t):
    id=t['trace_id']
    raw=urllib.request.urlopen('http://127.0.0.1:20786/api/v3/traces/'+id).read()
    (folder/(name+'.json')).write_bytes(raw)
    print(name,id,t['message'],t.get('duration_ms'))
    return id
for u in ('u01','u10','u20'):
    cart=[l for l in logs if l['message']==f'GET /cart/{u} 200']
    if sys.argv[1]=='after': cart=[l for l in cart if l['duration_ms']<120]
    save(u,max(cart,key=lambda l:l['duration_ms']) if u=='u20' and sys.argv[1]=='before' else cart[-1])
if sys.argv[1]=='before':
    for code in (201,502):
        visit=next(l for l in logs if l['message']==f'POST /checkout {code}')
        tid=save(str(code),visit)
        order=next(l for l in logs if l.get('trace_id')==tid and l.get('order_id') and l['service']=='orders')
        pay=next(l for l in logs if l.get('order_id')==order['order_id'] and l['service']=='payments')
        save('payment-'+str(code),pay)
        (folder/f'pair-{code}.jsonl').write_text(''.join(json.dumps(l,ensure_ascii=False)+'\n' for l in (order,pay)))
