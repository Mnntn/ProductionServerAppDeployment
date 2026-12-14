"""Объём трейсов за интервал: сколько спанов otel-collector принял от сервисов и сколько отправил
в Jaeger, а если настроен tail sampling — сколько трейсов он сохранил и под какие политики они подошли.

Запуск с компьютера (из папки стенда): bash scripts/stats.sh [секунд], по умолчанию 60 с.
Скрипт работает внутри контейнера loadgen: оттуда видны метрики collector (otel-collector:8888)
и статистика генератора нагрузки (localhost:8089).
"""
import json
import re
import sys
import time
import urllib.request
from datetime import datetime, timezone

COLLECTOR_METRICS = "http://otel-collector:8888/metrics"
LOADGEN_STATS = "http://localhost:8089/stats"
TS = "otelcol_processor_tail_sampling_"

LINE = re.compile(r"^([a-zA-Z_:][a-zA-Z0-9_:]*)(?:\{(.*)\})?\s+(\S+)")
LABEL = re.compile(r'(\w+)="((?:[^"\\]|\\.)*)"')


def scrape():
    """Все серии со страницы /metrics collector: список (имя без суффикса _total, метки, значение)."""
    with urllib.request.urlopen(COLLECTOR_METRICS, timeout=5) as response:
        text = response.read().decode("utf-8")
    series = []
    for line in text.splitlines():
        match = LINE.match(line)
        if match:
            name = match.group(1).removesuffix("_total")
            series.append((name, dict(LABEL.findall(match.group(2) or "")), float(match.group(3))))
    return series


def total(series, name, **labels):
    """Сумма значений всех серий метрики name с указанными метками."""
    return sum(value for metric, metric_labels, value in series
               if metric == name and all(metric_labels.get(k) == v for k, v in labels.items()))


def policies(series):
    """Имена политик tail sampling, которые встречаются в метриках."""
    return sorted({labels["policy"] for name, labels, _ in series
                   if name == TS + "count_traces_sampled" and "policy" in labels})


def percent(part, whole):
    return f"{100 * part / whole:.0f} %" if whole else "—"


def clock(timestamp):
    return datetime.fromtimestamp(timestamp, timezone.utc).strftime("%H:%M:%S")


def main():
    window = int(sys.argv[1]) if len(sys.argv) > 1 else 60
    if not 10 <= window <= 900:
        sys.exit("Длительность окна — от 10 до 900 секунд.")
    try:
        before, started = scrape(), time.time()
    except OSError as error:
        sys.exit(f"Не удалось получить метрики otel-collector ({COLLECTOR_METRICS}): {error}.\n"
                 "Проверьте: docker compose ps otel-collector и docker compose logs otel-collector --tail 30")
    print(f"Собираю данные {window} с, не закрывайте терминал...", flush=True)
    time.sleep(window)
    after, finished = scrape(), time.time()

    def delta(name, **labels):
        return total(after, name, **labels) - total(before, name, **labels)

    with urllib.request.urlopen(f"{LOADGEN_STATS}?from={started}&to={finished}", timeout=5) as response:
        load = json.load(response)
    accepted = delta("otelcol_receiver_accepted_spans")
    refused = delta("otelcol_receiver_refused_spans")
    sent = delta("otelcol_exporter_sent_spans")
    failed = delta("otelcol_exporter_send_failed_spans")
    seconds = finished - started

    print(f"\nОкно {clock(started)}–{clock(finished)} UTC ({seconds:.0f} с)\n")
    print(f"Запросов от loadgen ........... {load['total']}  "
          f"(ответов 5xx: {load['errors_5xx']}, медленнее 1 с: {load['slow']})")
    print(f"Спанов принял collector ....... {accepted:.0f}  ({accepted / seconds:.0f} в секунду)")
    print(f"Спанов отправил в Jaeger ...... {sent:.0f}  ({percent(sent, accepted)} от принятых)")
    if accepted < 0 or sent < 0:
        print("\nВНИМАНИЕ: collector перезапускался во время замера — повторите замер.")
    if refused > 0:
        print(f"ВНИМАНИЕ: collector отказался принять {refused:.0f} спанов (memory_limiter?).")
    if failed > 0:
        print(f"ВНИМАНИЕ: {failed:.0f} спанов не удалось отправить в Jaeger: docker compose ps jaeger.")

    names = policies(after)
    if not names:
        print("\nTail sampling не настроен: collector отправляет в Jaeger все спаны всех трейсов.")
        return
    decided = delta(TS + "global_count_traces_sampled")
    kept = delta(TS + "global_count_traces_sampled", sampled="true")
    print(f"\nTail sampling: решений по трейсам {decided:.0f}, сохранено {kept:.0f} ({percent(kept, decided)}), "
          f"отброшено {decided - kept:.0f}")
    print("Сколько трейсов подошло под каждую политику (трейс может подойти под несколько):")
    for name in names:
        print(f"  {name:<24} {delta(TS + 'count_traces_sampled', policy=name, sampled='true'):.0f}")


if __name__ == "__main__":
    main()
