#!/usr/bin/env bash
# Запуск из hw06. Результаты нового прогона не перезаписывают протокол.
set -euo pipefail
source ./env.sh
out=".local/run-$(date -u +%Y%m%dT%H%M%SZ)"
mkdir "$out"
exec > >(tee "$out/events.txt") 2>&1
k() { kubectl --context kind-c06-mesh -n shop "$@"; }
mark() { date -u "+%FT%TZ $*"; }
sample() {
  curl -fsS --max-time 5 http://127.0.0.1:20601/stats > "$out/$1.json"
  jq -c '[.time,.routes]' "$out/$1.json"
}
query() {
  curl -fsSG --max-time 5 http://127.0.0.1:20603/api/v1/query --data-urlencode "query=$2" |
    jq -e --arg query "$2" 'select(.status=="success" and (.data.result|length)>0) | {query:$query,result:.data.result}' > "$out/$1.json"
}
graph() {
  curl -fsS --max-time 5 'http://127.0.0.1:20602/kiali/api/namespaces/graph?namespaces=shop&graphType=versionedApp&duration=60s' |
    jq '
(.elements.nodes | map({key:.data.id,value:(.data.workload // .data.app)}) | from_entries) as $names |
{timestamp:(.timestamp|todate),duration,graphType,edges:[.elements.edges[].data | {from:$names[.source],to:$names[.target],healthStatus,responseTime,rates:.traffic.rates,responses:.traffic.responses}]}
' > "$out/$1-graph.json"
}
proxy() { k logs -l "app=$1" -c istio-proxy --prefix --since="$2" --tail=-1; }
fault=""
clear_fault() {
  if [[ -n "$fault" ]]; then
    k delete -f "$fault" --ignore-not-found --wait=false
    mark "off $fault"
    fault=""
  fi
}
inject() {
  fault=$1
  k apply -f "$fault"
  mark "on $fault"
}
fix() {
  k apply -f "$1"
  mark "fix $1"
}
for tool in jq curl kubectl istioctl; do command -v "$tool" >/dev/null; done
k wait --for=condition=Ready pod --all --timeout=90s
rules=$(k get vs,dr -o json)
bad_replica=$(k get deploy catalog-v2 --ignore-not-found -o name)
if [[ -n "$bad_replica" ]] || ! jq -e '
  (.items | length) == 1 and .items[0].kind == "VirtualService" and
  .items[0].metadata.name == "shop-ingress"
' <<< "$rules" >/dev/null; then
  echo 'Перед замерами в shop должен остаться только маршрут shop-ingress без catalog-v2.' >&2
  exit 1
fi
trap clear_fault EXIT
trap 'exit 130' INT TERM
mark baseline
sample baseline
graph baseline
jq -e 'all(.routes[]; .success_pct == 100) and .routes.product.degraded_pct == 0' "$out/baseline.json"
query ingress 'sum(rate(istio_requests_total{reporter="source",source_workload="istio-ingress",response_code=~"2.."}[1m])) / sum(rate(istio_requests_total{reporter="source",source_workload="istio-ingress"}[1m]))'
k logs deploy/shop -c shop --tail=10 > "$out/normal.log"
pods() { k get pods -l app=catalog -o json; }
before=$(pods | jq '[.items[].metadata.name]')
mark "delete $(jq -r '.[0]' <<< "$before")"
k delete pod "$(jq -r '.[0]' <<< "$before")" --wait=false
for _ in {1..60}; do
  new=$(pods | jq -r --argjson before "$before" '.items[] | select(.metadata.name as $n | $before | index($n)==null) | select(.status.conditions[]? | .type=="Ready" and .status=="True") | .metadata.name')
  [[ -n "$new" ]] && break
  sleep 1
done
[[ -n "$new" ]]
mark "Ready $new"
k get pods -l app=catalog
sleep 30
sample deletion
inject shop-mesh-stand/chaos/01-ranker-delay.yaml
sleep 55
sample cascade
proxy recommendations 55s | grep ' DI' | tail -3 > "$out/delay.log"
query ranker 'histogram_quantile(0.5, sum by (le, reporter) (rate(istio_request_duration_milliseconds_bucket{destination_workload="ranker"}[1m])))'
sleep 12
sample slow
graph slow
fix fixes/01-timeout.yaml
sleep 100
sample timeout
proxy shop 20s | grep ' UT' | tail -3 > "$out/timeout.log"
clear_fault
sleep 10
inject shop-mesh-stand/chaos/02-payments-errors.yaml
sleep 75
sample payments
proxy orders 70s | grep ' FI' | tail -3 > "$out/abort.log"
proxy shop 70s | grep 'POST /orders .* 502' | tail -3 >> "$out/abort.log"
fix fixes/02-retries.yaml
sleep 135
sample retries
query attempts 'sum(rate(istio_requests_total{reporter="destination",destination_workload="orders"}[2m])) / sum(rate(istio_requests_total{reporter="source",source_workload="shop",destination_service_name="orders"}[2m]))'
proxy shop 130s > "$out/shop.log"
k logs -l app=orders -c orders --since=135s --tail=-1 > "$out/orders.log"
clear_fault
inject shop-mesh-stand/chaos/03-catalog-bad-replica.yaml
k rollout status deploy/catalog-v2 --timeout=60s
mark 'v2 Ready'
k get pods -l app=catalog -o wide | tee "$out/catalog-pods.txt"
sleep 75
sample catalog
graph catalog
fix fixes/03-outlier-detection.yaml
sleep 20
shop_pods=$(k get pods -l app=shop -o json | jq -er '
  [.items[] | select(.metadata.deletionTimestamp == null) | .metadata.name] | unique |
  if length == 2 then .[] else error("Ожидались два пода shop") end')
while IFS= read -r pod; do
  printf 'pod/%s\n' "$pod"
  istioctl --context kind-c06-mesh -n shop proxy-config endpoint "$pod" --cluster 'outbound|8080||catalog.shop.svc.cluster.local'
done <<< "$shop_pods" > "$out/endpoints.txt"
sleep 55
sample ejected
proxy shop 75s | grep 'EJECT' > "$out/eject.log"
clear_fault
k delete -f fixes
mark reset
sleep 65
sample restored
k get pods
k get vs,dr
