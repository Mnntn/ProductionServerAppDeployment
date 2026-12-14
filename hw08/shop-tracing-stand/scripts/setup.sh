#!/usr/bin/env bash
# Запускает стенд «Магазин с трассировкой» (семинар 7) в Docker Compose, проект c07-tracing:
#   пять сервисов магазина на Python с OpenTelemetry SDK, генератор нагрузки loadgen,
#   OpenTelemetry Collector и Jaeger.
# Запуск из любой папки:  bash scripts/setup.sh
# Повторный запуск безопасен: работающие контейнеры не трогаются, остановленные запускаются,
# а те, чьё описание в compose.yaml изменилось, пересоздаются.
set -euo pipefail

PORTS="20780 20786 20788"
FRONTEND=http://127.0.0.1:20780
JAEGER=http://127.0.0.1:20786

# Папка стенда — относительно самого скрипта, поэтому неважно, откуда его запускают
# и есть ли в пути пробелы или кириллица.
STAND="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
START_TS=$(date +%s)

say()  { printf '\n==> %s\n' "$*"; }
info() { printf '    %s\n' "$*"; }
warn() { printf '    ВНИМАНИЕ: %s\n' "$*" >&2; }
die()  { printf '\nОШИБКА: %s\n' "$*" >&2; exit 1; }

# Версия вида 1.2.3 → число 1002003, чтобы сравнивать версии в любом bash (и в bash 3.2 на macOS).
vnum() { echo "$1" | sed -E 's/^[^0-9]*([0-9]+)\.([0-9]+)(\.([0-9]+))?.*/\1 \2 \4/' |
         awk '{ printf "%d\n", $1 * 1000000 + $2 * 1000 + ($3 == "" ? 0 : $3) }'; }

# --- 1. Инструменты ---------------------------------------------------------------------------
say "Проверяю инструменты"
command -v docker >/dev/null 2>&1 ||
  die "не найдена команда docker. Установите Docker Desktop (macOS, Windows), Colima (macOS) или Docker Engine (Linux) — см. README.md, «Требования»."
command -v curl >/dev/null 2>&1 ||
  die "не найдена команда curl. Linux/WSL: sudo apt install curl; на macOS curl есть в системе."
docker info >/dev/null 2>&1 ||
  die "Docker не отвечает. Запустите Docker Desktop (или «colima start») и повторите."
# Compose v2 бывает плагином (docker compose) или отдельной программой (docker-compose) — берём, что есть.
if docker compose version >/dev/null 2>&1; then
  DC=(docker compose)
elif command -v docker-compose >/dev/null 2>&1; then
  DC=(docker-compose)   # отдельно установленный Compose (например, Colima из Homebrew) — работает так же
else
  die "нет Docker Compose v2 — см. README.md, «Требования»."
fi
COMPOSE_VER=$("${DC[@]}" version --short 2>/dev/null || true)
[ -n "$COMPOSE_VER" ] ||
  die "«${DC[*]} version» не отвечает — см. README.md, «Требования»."
[ "$(vnum "$COMPOSE_VER")" -ge "$(vnum 2.20.0)" ] ||
  die "Docker Compose $COMPOSE_VER слишком старый, нужен 2.20 или новее (Compose v1 не подходит) — см. README.md, «Требования»."
info "docker $(docker version --format '{{.Server.Version}}' 2>/dev/null || echo '?'), compose $COMPOSE_VER (команда: ${DC[*]})"

MEM_BYTES=$(docker info --format '{{.MemTotal}}' 2>/dev/null || echo 0)
MEM_MB=$((MEM_BYTES / 1024 / 1024))
CPUS=$(docker info --format '{{.NCPU}}' 2>/dev/null || echo 0)
info "Docker: CPU $CPUS, памяти $MEM_MB МБ"
if [ "$MEM_MB" -gt 0 ] && [ "$MEM_MB" -lt 1800 ]; then
  die "Docker выделено слишком мало памяти ($MEM_MB МБ), нужно не меньше 2 ГБ — см. README.md, «Требования»."
fi
[ "$CPUS" -ge 2 ] || warn "Docker выделен $CPUS CPU; рекомендуется не меньше 2."

# --- 2. Порты и файлы -------------------------------------------------------------------------
cd "$STAND"
if [ -z "$("${DC[@]}" ps -q 2>/dev/null)" ]; then
  # Контейнеров стенда ещё нет — значит, порты должны быть свободны.
  for port in $PORTS; do
    if (exec 3<>"/dev/tcp/127.0.0.1/$port") 2>/dev/null; then
      die "порт 127.0.0.1:$port уже занят другой программой. Найдите её (macOS/Linux: lsof -iTCP:$port -sTCP:LISTEN, Windows: netstat -ano | findstr :$port) и остановите — см. README.md, «Если что-то не работает»."
    fi
  done
fi
# otel-collector и jaeger работают в контейнерах не от root: им нужно право читать свои конфиги.
chmod -R a+rX app loadgen otel-collector jaeger 2>/dev/null || true

# --- 3. Образ сервисов ------------------------------------------------------------------------
say "Собираю образ сервисов c07-tracing-app:1.0 (Python 3.12 + OpenTelemetry SDK)"
info "первый раз скачиваются python:3.12.16-slim и пакеты OpenTelemetry, это 0,5–2 минуты"
# Без метаданных сборки (provenance): иначе в новых Docker каждая пересборка даёт образу новый id
# и повторный setup.sh зря пересоздаёт все пять контейнеров магазина.
export BUILDX_NO_DEFAULT_ATTESTATIONS=1
"${DC[@]}" build frontend ||
  die "образ не собрался. Нужен интернет (pip скачивает пакеты из PyPI); подробности — в выводе выше."

# --- 4. Запуск ----------------------------------------------------------------------------------
say "Запускаю контейнеры (первый раз скачиваются образы otel-collector и jaeger, ≈ 160–170 МБ)"
if ! "${DC[@]}" up -d --wait --wait-timeout 300; then
  "${DC[@]}" ps -a
  die "не все контейнеры запустились. Логи: ${DC[*]} logs <сервис> --tail 50; см. README.md, «Если что-то не работает»."
fi

# --- 5. Проверка ------------------------------------------------------------------------------
say "Проверяю магазин и трассировку"
code=$(curl -s -o /dev/null -w '%{http_code}' -m 10 "$FRONTEND/cart/u01" || true)
[ "$code" = "200" ] ||
  die "магазин ответил «$code» вместо 200 на $FRONTEND/cart/u01. Логи: ${DC[*]} logs frontend cart catalog orders --tail 30"
info "магазин отвечает: GET /cart/u01 → 200"

# Список сервисов, у которых в Jaeger есть трейсы (API v3 Jaeger 2.x: {"services":["cart",...]}).
services=""
for i in $(seq 1 30); do
  services=$(curl -s -m 5 "$JAEGER/api/v3/services" 2>/dev/null | sed -n -E 's/.*"services":\[([^]]*)\].*/\1/p' | tr -d '"' || true)
  case ",$services," in *,frontend,*) break ;; esac
  [ "$i" -lt 30 ] || die "трейсы не доходят до Jaeger за минуту. Логи: ${DC[*]} logs otel-collector jaeger --tail 30"
  sleep 2
done
info "трейсы доходят до Jaeger, сервисы: $(echo "$services" | sed 's/,/, /g')"

say "Стенд готов за $(( $(date +%s) - START_TS )) с"
info "Магазин (frontend):  http://localhost:20780/cart/u01"
info "Jaeger:              http://localhost:20786"
info "Метрики collector:   http://localhost:20788/metrics"
info "Нагрузка уже идёт (в среднем 4 запроса/с), сводка: ${DC[*]} logs loadgen --tail 5"
info "Остановить на время: ${DC[*]} stop · удалить стенд: bash scripts/teardown.sh"
