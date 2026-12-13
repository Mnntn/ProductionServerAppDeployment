#!/usr/bin/env bash
# Проверка сохранённых результатов без повторного запуска кластера.
set -euo pipefail
cd "$(dirname "$0")"
jq -e '
  def healthy: .product.success_pct == 100 and .checkout.success_pct == 100;
  (.baseline.routes | healthy) and (.deletion.routes | healthy) and
  (.slow.routes | .product.errors.timeout > 0 and .checkout.errors.timeout > 0) and
  (.timeout.routes | healthy and .product.degraded_pct == 100) and
  (.payments.routes.checkout.success_pct < .retries.routes.checkout.success_pct) and
  (.catalog.routes.product.errors["502"] > 0) and (.ejected.routes | healthy) and
  (.restored.routes | healthy and .product.degraded_pct == 0)
' results/samples.json >/dev/null
awk -F '\t' 'NR>1 { count++; ok+=($2==201); attempts+=$5 }
  END { printf "%d/%d, %.1f%%, %d attempts\n",ok,count,100*ok/count,attempts
        exit !(count==117 && ok==114 && attempts==165) }' results/orders-2m.tsv
fail() { echo "$1" >&2; exit 1; }

# В access log Envoy поле X-Request-Id идёт сразу после User-Agent.
request_id=$(awk -F'"' 'NR==1 && $2=="POST /orders HTTP/1.1" && $3 ~ /^ 502 URX / {print $10}' results/urx.log)
[[ -n "$request_id" && "$request_id" != "-" ]] || fail 'Нет request_id для 502 URX'
tail -n +2 results/urx.log | jq -se --arg id "$request_id" '
  length == 3 and all(.[];
    .request_id == $id and .service == "orders" and .status == 502 and
    .calls[0].to == "payments" and .calls[0].status == 503 and
    (.order_id | type == "string" and length > 0)) and
  (map(.order_id) | unique | length) == 3
' >/dev/null || fail 'Три попытки orders не подтверждают запрос с 502 URX'
jq -se '
  map(.status) == [500,200] and map(.version) == ["v2","v1"] and
  (.[0].request_id | type == "string" and length > 0) and
  .[0].request_id == .[1].request_id and .[0].path == .[1].path
' results/catalog-retry.log >/dev/null || fail 'Не подтверждён повтор запроса к каталогу'

cluster='outbound|8080||catalog.shop.svc.cluster.local'
endpoint=$(awk '/^catalog-v2-/ {print $6 ":8080"}' results/catalog-pods.txt)
failed=$(awk -v ep="$endpoint" -v cluster="$cluster" '
  /^pod\// {pod=$1; next}
  $3=="FAILED" {
    if (pod !~ /^pod\/shop-/ || $1!=ep || $2!="HEALTHY" || $4!=cluster || seen[pod]++) exit 1
    print pod
    count++
  }
  END {if (count!=2) exit 1}
' results/endpoints.txt | LC_ALL=C sort) || fail 'Оба прокси shop должны отметить catalog-v2 как FAILED'
ejected=$(jq -Rr --arg ep "$endpoint" --arg cluster "$cluster" '
  capture("^\\[(?<pod>pod/shop-[^/]+)/istio-proxy\\] (?<data>.*)$") |
  (.data | fromjson) as $event |
  select($event.action == "EJECT" and $event.enforced == true and
         $event.cluster_name == $cluster and $event.upstream_url == $ep) | .pod
' results/eject.log | LC_ALL=C sort -u)
[[ "$failed" == "$ejected" ]] || fail 'Список прокси с EJECT не совпадает с FAILED'
echo 'Проверки пройдены'
