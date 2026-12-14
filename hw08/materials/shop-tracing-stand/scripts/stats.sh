#!/usr/bin/env bash
# Замер объёма трейсов (задание 3): сколько спанов otel-collector принял от сервисов магазина
# и сколько отправил в Jaeger за интервал, а если настроен tail sampling — сколько трейсов сохранено.
# Запуск из любой папки:  bash scripts/stats.sh [секунд]   (по умолчанию 60, от 10 до 900)
# Сам замер делает loadgen/stats.py внутри контейнера loadgen.
set -euo pipefail

STAND="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
WINDOW="${1:-60}"
case "$WINDOW" in
  ''|*[!0-9]*) echo "ОШИБКА: длительность — целое число секунд, например: bash scripts/stats.sh 60" >&2; exit 1 ;;
esac

cd "$STAND"
# Compose v2 бывает плагином (docker compose) или отдельной программой (docker-compose) — берём, что есть.
if docker compose version >/dev/null 2>&1; then DC=(docker compose)
elif command -v docker-compose >/dev/null 2>&1; then DC=(docker-compose)
else echo "ОШИБКА: нет Docker Compose v2 — см. README.md, «Требования»." >&2; exit 1; fi

if [ -z "$("${DC[@]}" ps -q --status running loadgen 2>/dev/null)" ]; then
  echo "ОШИБКА: контейнер loadgen не запущен. Запустите стенд: bash scripts/setup.sh" >&2
  exit 1
fi
"${DC[@]}" exec -T loadgen python stats.py "$WINDOW"
