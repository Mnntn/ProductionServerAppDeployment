#!/usr/bin/env bash
# Полностью удаляет стенд «Магазин с трассировкой»: контейнеры и сеть проекта c07-tracing
# и собранный образ сервисов c07-tracing-app:1.0. Трейсы хранились только в памяти Jaeger —
# они пропадут. Ваши правки в файлах стенда (app/, otel-collector/) остаются на месте.
#
# Запуск из любой папки:  bash scripts/teardown.sh
# Скачанные образы (python, otel-collector, jaeger) остаются на диске, чтобы следующий запуск
# был быстрым. Удалить и их:  bash scripts/teardown.sh --images
# Если нужно только освободить память до следующего раза — не удаляйте, а остановите стенд:
#   docker compose stop        (запустить снова: docker compose start)
set -euo pipefail

STAND="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$STAND"

die() { printf 'ОШИБКА: %s\n' "$*" >&2; exit 1; }
command -v docker >/dev/null 2>&1 || die "не найдена команда docker."
docker info >/dev/null 2>&1 || die "Docker не отвечает. Запустите Docker и повторите."
# Compose v2 бывает плагином (docker compose) или отдельной программой (docker-compose) — берём, что есть.
if docker compose version >/dev/null 2>&1; then DC=(docker compose)
elif command -v docker-compose >/dev/null 2>&1; then DC=(docker-compose)
else die "нет Docker Compose v2 — см. README.md, «Требования»."; fi

# --volumes: ещё и безымянный том /tmp, который создаёт образ jaeger (именованных томов у стенда нет).
if [ "${1:-}" = "--images" ]; then
  "${DC[@]}" down --remove-orphans --volumes --rmi all
  echo "Стенд удалён вместе со всеми его образами."
else
  "${DC[@]}" down --remove-orphans --volumes
  docker image rm c07-tracing-app:1.0 >/dev/null 2>&1 || true
  echo "Стенд удалён. Скачанные образы оставлены; удалить и их: bash scripts/teardown.sh --images"
fi
