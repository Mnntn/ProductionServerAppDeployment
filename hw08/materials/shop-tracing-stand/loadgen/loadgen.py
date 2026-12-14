"""Генератор нагрузки стенда «Магазин с трассировкой» (семинар 7). Только стандартная библиотека.

В среднем RATE запросов в секунду во frontend (по умолчанию 4). Запросы приходят в случайные
моменты и не ждут друг друга: медленный ответ не замедляет поток запросов.
  50 % — GET /cart/{user}           пользователи u01 ... u20 равновероятно;
  30 % — POST /checkout {"user": ...}
  20 % — GET /product/{product_id}  товары 1 ... 40.
Раз в 30 с печатает сводку: число запросов, медиана (p50) и p95 времени ответа, ответы 5xx.

Сам генератор трейсы не пишет: трейс начинается во frontend, как у настоящего пользователя.
Для scripts/stats.sh генератор отдаёт свою статистику по HTTP на внутреннем порту 8089:
  GET /stats?from=<unix-время>&to=<unix-время>  — запросы, начатые в этом интервале.
"""
import json
import math
import os
import random
import signal
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

FRONTEND = os.environ.get("FRONTEND_URL", "http://frontend:8080")
RATE = max(0.1, float(os.environ.get("RATE", "4")))
REPORT_EVERY = 30   # с, как часто печатать сводку
SLOW = 1.0          # с, какой ответ считаем медленным
KINDS = {"cart": "корзина", "checkout": "оформление", "product": "товар"}

opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # без системных прокси
records = deque(maxlen=50000)  # (время начала, вид запроса, код ответа или None, длительность в с)
records_lock = threading.Lock()


def one_request():
    """Отправить один случайный запрос и записать результат."""
    kind = random.choices(["cart", "checkout", "product"], weights=[50, 30, 20])[0]
    user = f"u{random.randint(1, 20):02d}"
    if kind == "cart":
        request = urllib.request.Request(f"{FRONTEND}/cart/{user}")
    elif kind == "checkout":
        request = urllib.request.Request(f"{FRONTEND}/checkout", method="POST",
                                         data=json.dumps({"user": user}).encode(),
                                         headers={"Content-Type": "application/json"})
    else:
        request = urllib.request.Request(f"{FRONTEND}/product/{random.randint(1, 40)}")
    started_at, started = time.time(), time.monotonic()
    try:
        with opener.open(request, timeout=10) as response:
            response.read()
            status = response.status
    except urllib.error.HTTPError as error:  # 4xx и 5xx — это тоже ответ
        error.read()
        status = error.code
    except OSError:
        status = None  # frontend недоступен (например, перезапускается)
    with records_lock:
        records.append((started_at, kind, status, time.monotonic() - started))


def percentile(sorted_values, q):
    """Перцентиль по ближайшему рангу: значение, не меньше которого q-доля выборки."""
    if not sorted_values:
        return None
    return sorted_values[max(0, math.ceil(q * len(sorted_values)) - 1)]


def summarize(since, until):
    """Статистика по запросам, начатым в интервале [since, until)."""
    with records_lock:
        rows = [row for row in records if since <= row[0] < until]
    result = {"from": since, "to": until, "total": len(rows), "errors_5xx": 0, "slow": 0,
              "unreachable": 0, "by_kind": {}}
    for kind in KINDS:
        durations = sorted(row[3] for row in rows if row[1] == kind and row[2] is not None)
        kind_rows = [row for row in rows if row[1] == kind]
        stats = {"count": len(kind_rows),
                 "errors_5xx": sum(1 for row in kind_rows if row[2] is not None and row[2] >= 500),
                 "slow": sum(1 for row in kind_rows if row[2] is not None and row[3] >= SLOW),
                 "unreachable": sum(1 for row in kind_rows if row[2] is None),
                 "p50": percentile(durations, 0.50), "p95": percentile(durations, 0.95)}
        result["by_kind"][kind] = stats
        for key in ("errors_5xx", "slow", "unreachable"):
            result[key] += stats[key]
    return result


def seconds(value):
    return "—" if value is None else f"{value:.2f}".replace(".", ",") + " с"


def reporter():
    """Раз в REPORT_EVERY секунд печатает сводку за прошедший интервал."""
    while True:
        time.sleep(REPORT_EVERY)
        now = time.time()
        summary = summarize(now - REPORT_EVERY, now)
        parts = []
        for kind, title in KINDS.items():
            stats = summary["by_kind"][kind]
            extra = f", 5xx: {stats['errors_5xx']}" if stats["errors_5xx"] else ""
            parts.append(f"{title} {stats['count']} (p50 {seconds(stats['p50'])}, p95 {seconds(stats['p95'])}{extra})")
        if summary["unreachable"]:
            parts.append(f"без ответа: {summary['unreachable']}")
        clock = datetime.now(timezone.utc).strftime("%H:%M:%SZ")
        print(f"loadgen {clock} за {REPORT_EVERY} с: " + " · ".join(parts), flush=True)


class StatsHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass

    def do_GET(self):
        url = urllib.parse.urlsplit(self.path)
        if url.path != "/stats":
            self.send_error(404)
            return
        query = urllib.parse.parse_qs(url.query)
        try:
            until = float(query.get("to", [time.time()])[0])
            since = float(query.get("from", [until - 60])[0])
        except ValueError:
            self.send_error(400)
            return
        data = json.dumps(summarize(since, until)).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def main():
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))  # быстрое завершение по docker stop
    stats_server = ThreadingHTTPServer(("0.0.0.0", 8089), StatsHandler)
    threading.Thread(target=stats_server.serve_forever, daemon=True).start()
    threading.Thread(target=reporter, daemon=True).start()
    print(f"loadgen: в среднем {RATE:g} запроса/с в {FRONTEND}; сводка раз в {REPORT_EVERY} с", flush=True)
    pool = ThreadPoolExecutor(max_workers=64)
    next_at = time.monotonic()
    while True:
        next_at += random.expovariate(RATE)  # случайные интервалы со средним 1/RATE (поток Пуассона)
        delay = next_at - time.monotonic()
        if delay > 0:
            time.sleep(delay)
        pool.submit(one_request)


if __name__ == "__main__":
    main()
