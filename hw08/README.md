# HW8. Где теряется время

В [отчёте](report.pdf) на страницах 1–3 собраны решения Л1–Л3, на страницах 4–5 — рабочий лист семинара. На страницах 6–15 приведены замеры, снимки Jaeger, фрагменты кода и ответы на вопросы.

## Проверка без Docker

Из hw08 выполните `python3 src/verify.py`. Скрипт сверяет ответы корзины, медианы, структуру спанов, пересечение параллельных вызовов и сохранённые результаты поиска заказов. Для подробностей выполните `python3 src/check.py evidence/before/u20.json evidence/after/u20.json evidence/after/502.json`.

В evidence находятся исходный замер before.txt, контроль с исправленным кодом control.txt и замер с tail sampling after.txt. В before/ и after/ лежат ответы API, логи и снимки Jaeger. Время в логах указано в UTC, в Jaeger — по Москве. В audit.txt перечислены 71 запрос оформления за последнюю минуту, их HTTP-коды и число найденных спанов. Ответы Jaeger для сохранённых заказов лежат в audit/. В window.jsonl взят запас по краям интервала, точные границы для сверки взяты из after.txt. Полный diff находится в changes.diff.

## Запуск решения

Из shop-tracing-stand выполните команды ниже. Стенд генерирует случайную нагрузку, поэтому новые числа будут другими.

```bash
bash scripts/setup.sh
docker compose ps
sleep 22
bash scripts/stats.sh 60
docker compose logs --tail 2 loadgen
curl -fsS http://127.0.0.1:20780/cart/u20
docker compose logs --no-log-prefix orders payments | tail -20
docker compose stop
```

Jaeger доступен на порту 20786. Для проверки выберите frontend и POST /checkout, затем код 502 или 201. Дождитесь решения Collector. После остановки Jaeger его история исчезает, поэтому для исходных trace_id используйте файлы из evidence.

## Повторение трёх замеров

Для отдельного прогона из hw08 сделайте новую копию исходного стенда. Основной стенд должен быть остановлен. Команды работают в отдельном проекте Compose и не перезаписывают доказательства.

```bash
run=$(mktemp -d "$PWD/replay.XXXXXX")
cp -R materials/shop-tracing-stand "$run/stand"
cd "$run/stand"
export COMPOSE_PROJECT_NAME=hw08-replay
bash scripts/setup.sh
bash scripts/stats.sh 60 | tee ../before.txt
measure_cart() {
  for i in 1 2 3; do
    for u in u01 u10 u20; do
      curl -fsS -o /dev/null -w "$u %{time_total}\\n" "http://127.0.0.1:20780/cart/$u"
    done
  done
  docker compose logs --tail 2 loadgen
}
measure_cart | tee ../cart-before.txt
cp ../../shop-tracing-stand/app/{frontend,orders}.py app/
docker compose restart orders frontend
docker compose up -d --wait
sleep 5
bash scripts/stats.sh 60 | tee ../control.txt
measure_cart | tee ../cart-after.txt
cp ../../shop-tracing-stand/otel-collector/config.yaml otel-collector/
docker compose restart otel-collector
sleep 22
date -u +%FT%TZ > ../window.txt
bash scripts/stats.sh 60 | tee ../after.txt
date -u +%FT%TZ >> ../window.txt
sleep 16
docker compose logs --no-log-prefix --since 110s frontend cart catalog orders payments > ../window.jsonl
mkdir -p ../evidence/after
cp ../{window.txt,window.jsonl,after.txt} ../evidence/
(cd .. && python3 ../src/audit.py)
docker compose stop
unset COMPOSE_PROJECT_NAME
```

Сверка выполняется до остановки Jaeger. Скрипты сбора пишут в относительную папку evidence, поэтому запускайте их в отдельной копии.
