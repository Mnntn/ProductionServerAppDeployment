#!/bin/bash
set -eu
cd "$(dirname "$0")/.."
dest=evidence/$1
mkdir -p "$dest"
for i in 1 2 3; do
  for u in u01 u10 u20; do
    curl -fsS -o "$dest/$u-$i.json" -w "$u %{time_total}\n" "http://127.0.0.1:20780/cart/$u"
  done
done | tee "$dest/curl.txt"
sleep 3
cd shop-tracing-stand
docker compose ps > "../$dest/ps.txt"
docker compose logs --no-log-prefix loadgen --tail 2 > "../$dest/loadgen.txt"
docker compose logs --no-log-prefix --since 2m frontend cart catalog orders payments > "../$dest/services.jsonl"
