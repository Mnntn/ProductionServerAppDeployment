"""Учебный сервис заказов (orders) для семинара «Дежурство по сервису заказов».

Только стандартная библиотека Python, без фреймворков.

  POST /orders     создать заказ, тело {"items": N}, N от 1 до 10
  GET  /ready      проверка готовности (readiness)
  GET  /metrics    метрики в текстовом формате Prometheus
  POST /fault/on   включить учебную неисправность (по команде преподавателя)
  POST /fault/off  выключить её

Каждое событие — одна JSON-строка в stdout и в файле /logs/orders.jsonl;
оттуда его забирает Filebeat и отправляет в Elasticsearch.

Совет: во время семинара сначала расследуйте инцидент по метрикам и логам,
а этот код читайте уже после — так интереснее.
"""
import json
import os
import random
import re
import signal
import sys
import threading
import time
import uuid
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

VERSION = "1.4.2"
LOG_FILE = os.environ.get("LOG_FILE", "/logs/orders.jsonl")
BUCKETS = [0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5]  # границы гистограммы, с; +Inf добавляется при выводе
LABELS = 'method="POST",route="/orders"'
REQUEST_ID_RE = re.compile(r"[A-Za-z0-9._:-]{1,64}")  # какие X-Request-ID принимаем от клиента

lock = threading.Lock()  # защищает всё общее состояние ниже (запросы обрабатываются в разных потоках)
log_lock = threading.Lock()
START_TIME = time.time()


def utc_now():
    """Текущее время в UTC с миллисекундами: 2026-11-11T14:03:12.345Z"""
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


fault = {"on": False, "since": utc_now()}
payment_attempts = 0
metrics = {
    # Все три серии счётчика создаём сразу с нулём: тогда серия code="502" существует
    # ещё до первой ошибки, и запрос «доля ошибок» возвращает 0, а не «No data».
    "requests": {"201": 0, "400": 0, "502": 0},
    "buckets": [0] * len(BUCKETS),  # кумулятивные счётчики: сколько запросов уложилось в <= le
    "sum": 0.0,
    "count": 0,
    "inflight": 0,
}
log_file = open(LOG_FILE, "a", encoding="utf-8")


def log(level, action, request_id, message, **fields):
    """Пишет одно событие: JSON-строку в stdout и в файл для Filebeat."""
    event = {"@timestamp": utc_now(), "level": level, "app": "orders", "version": VERSION,
             "action": action, "request_id": request_id, "message": message, **fields}
    line = json.dumps(event, ensure_ascii=False)
    with log_lock:
        print(line, flush=True)
        log_file.write(line + "\n")
        log_file.flush()


def call_payments():
    """Имитация вызова внешней зависимости payments. Возвращает (канал, статус ответа, причина)."""
    global payment_attempts
    with lock:
        attempt = payment_attempts
        payment_attempts += 1
        fault_on = fault["on"]
    # Взвешенный round-robin 3:1 — каждая четвёртая попытка уходит в резервный канал.
    channel = "reserve" if attempt % 4 == 3 else "primary"
    if channel == "reserve" and fault_on:
        time.sleep(random.uniform(0.020, 0.040))
        return channel, 401, "invalid_token"  # резервный канал отклоняет токен
    if channel == "primary":
        time.sleep(random.uniform(0.040, 0.120))
    else:
        time.sleep(random.uniform(0.060, 0.180))
    return channel, 200, None


def observe(code, seconds):
    """Обновляет метрики запроса POST /orders."""
    with lock:
        metrics["requests"][code] = metrics["requests"].get(code, 0) + 1
        for i, le in enumerate(BUCKETS):
            if seconds <= le:
                metrics["buckets"][i] += 1
        metrics["sum"] += seconds
        metrics["count"] += 1  # это же и значение бакета le="+Inf"


def render_metrics():
    """Текстовый формат Prometheus 0.0.4: строки HELP/TYPE и затем значения."""
    with lock:
        lines = ["# HELP orders_requests_total Total number of POST /orders requests by HTTP status code.",
                 "# TYPE orders_requests_total counter"]
        for code, value in metrics["requests"].items():
            lines.append(f'orders_requests_total{{{LABELS},code="{code}"}} {value}')
        lines += ["# HELP orders_request_duration_seconds Duration of POST /orders requests in seconds.",
                  "# TYPE orders_request_duration_seconds histogram"]
        for le, value in zip(BUCKETS, metrics["buckets"]):
            lines.append(f'orders_request_duration_seconds_bucket{{{LABELS},le="{le}"}} {value}')
        lines += [f'orders_request_duration_seconds_bucket{{{LABELS},le="+Inf"}} {metrics["count"]}',
                  f'orders_request_duration_seconds_sum{{{LABELS}}} {metrics["sum"]:.6f}',
                  f'orders_request_duration_seconds_count{{{LABELS}}} {metrics["count"]}',
                  "# HELP orders_inflight_requests Number of POST /orders requests being processed right now.",
                  "# TYPE orders_inflight_requests gauge",
                  f'orders_inflight_requests {metrics["inflight"]}']
    lines += ["# HELP orders_build_info Build information of the orders service.",
              "# TYPE orders_build_info gauge",
              f'orders_build_info{{version="{VERSION}"}} 1',
              "# HELP process_start_time_seconds Start time of the process since unix epoch in seconds.",
              "# TYPE process_start_time_seconds gauge",
              f"process_start_time_seconds {START_TIME:.3f}"]
    return "\n".join(lines) + "\n"


class Handler(BaseHTTPRequestHandler):
    server_version = "orders/" + VERSION

    def log_message(self, format, *args):
        pass  # стандартный access-лог http.server выключен: пишем только свои JSON-события

    def send_body(self, status, data, content_type, request_id=None):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        if request_id:
            self.send_header("X-Request-ID", request_id)
        self.end_headers()
        self.wfile.write(data)

    def send_json(self, status, body, request_id=None):
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        self.send_body(status, data, "application/json; charset=utf-8", request_id)

    def route(self):
        return self.path.split("?", 1)[0]

    def do_GET(self):
        if self.route() == "/ready":
            # Readiness проверяет только то, что процесс жив и принимает запросы.
            self.send_json(200, {"ready": True})
        elif self.route() == "/metrics":
            self.send_body(200, render_metrics().encode("utf-8"), "text/plain; version=0.0.4; charset=utf-8")
        else:
            self.send_json(404, {"error": "not found"})

    def do_POST(self):
        if self.route() == "/orders":
            self.handle_order()
        elif self.route() in ("/fault/on", "/fault/off"):
            enable = self.route() == "/fault/on"
            with lock:  # ничего не логируем: причину ищут по логам запросов
                if fault["on"] != enable:
                    fault["on"], fault["since"] = enable, utc_now()
                state = {"fault": fault["on"], "since": fault["since"]}
            self.send_json(200, state)
        else:
            self.send_json(404, {"error": "not found"})

    def read_items(self):
        """Читает тело запроса. Возвращает значение поля items или None."""
        try:
            length = min(int(self.headers.get("Content-Length") or 0), 65536)
            body = json.loads(self.rfile.read(length)) if length > 0 else None
        except ValueError:
            return None
        return body.get("items") if isinstance(body, dict) else None

    def handle_order(self):
        started = time.monotonic()
        rid = self.headers.get("X-Request-ID", "").strip()
        if not REQUEST_ID_RE.fullmatch(rid):
            rid = "req-" + uuid.uuid4().hex[:8]
        with lock:
            metrics["inflight"] += 1
        try:
            items = self.read_items()
            is_int = isinstance(items, int) and not isinstance(items, bool)
            log("INFO", "order.received", rid, "order request received",
                method="POST", route="/orders", items=items if is_int and abs(items) < 10**9 else None)

            if not (is_int and 1 <= items <= 10):
                code, level, message = 400, "WARN", "order rejected: invalid request"
                body = {"error": "items must be an integer from 1 to 10", "request_id": rid}
                extra = {"reason": "validation_failed"}
            else:
                pay_started = time.monotonic()
                channel, upstream_status, reason = call_payments()
                pay_ms = round((time.monotonic() - pay_started) * 1000)
                if upstream_status == 200:
                    log("INFO", "payment.approved", rid, "payment approved",
                        payment_channel=channel, upstream="payments", upstream_status=upstream_status,
                        duration_ms=pay_ms)
                    order_id = "ord-" + uuid.uuid4().hex[:8]
                    code, level, message = 201, "INFO", "order created"
                    body = {"order_id": order_id, "request_id": rid, "status": "paid"}
                    extra = {"payment_channel": channel, "order_id": order_id}
                else:
                    log("ERROR", "payment.rejected", rid, "payment rejected by provider",
                        payment_channel=channel, upstream="payments", upstream_status=upstream_status,
                        duration_ms=pay_ms, reason=reason)
                    # Клиенту — только общий текст ошибки, без деталей про каналы и токены.
                    code, level, message = 502, "ERROR", "order failed: payment provider error"
                    body = {"error": "payment provider error", "request_id": rid}
                    extra = {"payment_channel": channel}

            time.sleep(0.003)  # чтобы order.finished не попал в ту же миллисекунду, что и предыдущее событие
            elapsed = time.monotonic() - started
            log(level, "order.finished", rid, message,
                http_status=code, duration_ms=round(elapsed * 1000), **extra)
            observe(str(code), elapsed)
            self.send_json(code, body, rid)
        finally:
            with lock:
                metrics["inflight"] -= 1


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))  # быстрое завершение по docker stop
    ThreadingHTTPServer(("0.0.0.0", 8080), Handler).serve_forever()
