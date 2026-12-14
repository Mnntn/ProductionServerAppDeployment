"""Общий код пяти сервисов учебного магазина (семинар 7): frontend, cart, catalog, orders, payments.

Что здесь есть:
  1. Настройка OpenTelemetry SDK: кто мы (Resource, service.name), как копить спаны
     (BatchSpanProcessor) и куда их отправлять (OTLPSpanExporter -> OpenTelemetry Collector).
  2. HTTP-сервер на стандартной библиотеке (ThreadingHTTPServer, поток на запрос). На каждый
     входящий запрос сервер достаёт контекст трассировки из заголовка traceparent и открывает
     SERVER-спан с именем «метод шаблон-пути», например «GET /products/{product_id}».
  3. Функция call() для вызова соседних сервисов: открывает CLIENT-спан и кладёт traceparent
     в заголовки исходящего запроса. Так трейс переходит из сервиса в сервис.
  4. Функция db(): имитация запроса к базе данных (CLIENT-спан с атрибутами db.* и ожидание).
  5. Логи: одно событие — одна JSON-строка в stdout, с trace_id и span_id текущего спана.

Пункты 2 и 3 за вас обычно делает автоматическое инструментирование (пакеты
opentelemetry-instrumentation-*). Здесь они написаны вручную, чтобы было видно, как это устроено.

Переменные окружения (задаются в compose.yaml):
  OTEL_SERVICE_NAME            имя сервиса в трейсах (service.name);
  OTEL_EXPORTER_OTLP_ENDPOINT  куда отправлять спаны, например http://otel-collector:4318;
  OTEL_BSP_SCHEDULE_DELAY      как часто отправлять накопленные спаны, мс;
  OTEL_RESOURCE_ATTRIBUTES     дополнительные атрибуты ресурса;
  SERVICE_VERSION              версия сервиса (service.version);
  PORT                         порт HTTP-сервера, по умолчанию 8080.
"""
import json
import os
import re
import signal
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from opentelemetry import propagate, trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.trace import SpanKind, Status, StatusCode

SERVICE = os.environ.get("OTEL_SERVICE_NAME", "unknown")
VERSION = os.environ.get("SERVICE_VERSION", "1.0.0")
PORT = int(os.environ.get("PORT", "8080"))

# ---------------------------------------------------------------- 1. OpenTelemetry SDK
# Resource описывает, кто отправляет спаны. service.name SDK берёт из OTEL_SERVICE_NAME.
provider = TracerProvider(resource=Resource.create({"service.version": VERSION}))
# Готовые спаны копятся в памяти и пачками уходят по OTLP/HTTP раз в OTEL_BSP_SCHEDULE_DELAY мс.
provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
trace.set_tracer_provider(provider)
tracer = trace.get_tracer("shop." + SERVICE, VERSION)


# ---------------------------------------------------------------- 5. Логи
_log_lock = threading.Lock()


def utc_now():
    """Текущее время в UTC с миллисекундами: 2026-11-13T10:03:12.345Z"""
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def log(level, message, **fields):
    """Пишет событие одной JSON-строкой в stdout. Смотреть: docker compose logs <сервис>.

    Если в этот момент открыт спан, в строку попадают trace_id и span_id: по trace_id
    строку лога можно найти в Jaeger, а трейс — в логах.
    """
    event = {"time": utc_now(), "level": level, "service": SERVICE}
    context = trace.get_current_span().get_span_context()
    if context.is_valid:
        event["trace_id"] = trace.format_trace_id(context.trace_id)
        event["span_id"] = trace.format_span_id(context.span_id)
    event["message"] = message
    event.update(fields)
    line = json.dumps(event, ensure_ascii=False) + "\n"
    with _log_lock:
        sys.stdout.write(line)
        sys.stdout.flush()


# ---------------------------------------------------------------- 4. «База данных»
def db(span_name, system, statement, seconds):
    """Имитация запроса к базе данных: CLIENT-спан с атрибутами db.* и ожидание seconds секунд."""
    with tracer.start_as_current_span(span_name, kind=SpanKind.CLIENT, attributes={
            "db.system.name": system, "db.query.text": statement}):
        time.sleep(seconds)


# ---------------------------------------------------------------- 3. Вызов соседних сервисов
_opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # без системных прокси


def call(service, method, url, body=None, route=None, timeout=5.0):
    """Запрос к соседнему сервису. Возвращает (код ответа, JSON-тело) или (None, None), если
    сервис недоступен.

    route — шаблон пути для имени спана, например "/products/{product_id}": в имени спана не
    должно быть конкретных id, иначе в Jaeger будут тысячи «разных» операций.
    """
    target = urllib.parse.urlsplit(url)
    name = f"{method} {route or target.path}"
    with tracer.start_as_current_span(name, kind=SpanKind.CLIENT, attributes={
            "http.request.method": method, "url.full": url, "server.address": target.hostname,
            "server.port": target.port or 80, "peer.service": service}) as span:
        headers = {"Content-Type": "application/json"}
        # Заголовок traceparent: id трейса и id этого CLIENT-спана. Сервис-получатель извлечёт
        # его и продолжит тот же трейс. Без этой строки трейс оборвётся.
        propagate.inject(headers)
        data = None if body is None else json.dumps(body).encode("utf-8")
        request = urllib.request.Request(url, data=data, method=method, headers=headers)
        try:
            with _opener.open(request, timeout=timeout) as response:
                status, raw = response.status, response.read()
        except urllib.error.HTTPError as error:  # 4xx и 5xx — это тоже ответ сервиса
            status, raw = error.code, error.read()
        except OSError as error:  # соединение не установлено, таймаут
            span.record_exception(error)
            span.set_status(Status(StatusCode.ERROR, f"{service} unavailable"))
            return None, None
        span.set_attribute("http.response.status_code", status)
        if status >= 400:  # для CLIENT-спанов ошибкой считаются ответы 4xx и 5xx
            span.set_status(Status(StatusCode.ERROR))
        try:
            return status, (json.loads(raw) if raw else None)
        except ValueError:
            return status, None


# ---------------------------------------------------------------- 2. HTTP-сервер
ROUTES = []  # (метод, регулярное выражение, шаблон пути, функция)


def route(method, template):
    """Декоратор: @route("GET", "/products/{product_id}") связывает путь с функцией.

    Функция получает Request и параметры пути, а возвращает (код ответа, тело-словарь).
    """
    pattern = re.compile("^" + re.sub(r"\{(\w+)\}", r"(?P<\1>[^/]+)", template) + "$")

    def register(func):
        ROUTES.append((method, pattern, template, func))
        return func
    return register


class Request:
    """То, что нужно обработчику: метод, путь, параметры строки запроса, JSON-тело."""

    def __init__(self, method, path, query, body):
        self.method, self.path, self.body = method, path, body
        self.query = {key: values[0] for key, values in urllib.parse.parse_qs(query).items()}

    @property
    def json(self):
        try:
            data = json.loads(self.body) if self.body else None
        except ValueError:
            return None
        return data if isinstance(data, dict) else None


class Handler(BaseHTTPRequestHandler):
    server_version = f"shop-{SERVICE}/{VERSION}"

    def log_message(self, format, *args):
        pass  # стандартный access-лог http.server выключен: пишем свои JSON-строки

    def do_GET(self):
        self.handle_request("GET")

    def do_POST(self):
        self.handle_request("POST")

    def handle_request(self, method):
        url = urllib.parse.urlsplit(self.path)
        if url.path == "/healthz":  # проверка готовности для Docker: без трейсов и логов
            return self.reply(200, {"status": "ok"})
        length = min(int(self.headers.get("Content-Length") or 0), 65536)
        request = Request(method, url.path, url.query, self.rfile.read(length) if length else b"")
        func, template, params = None, None, {}
        for route_method, pattern, route_template, route_func in ROUTES:
            match = pattern.match(url.path)
            if match and route_method == method:
                func, template, params = route_func, route_template, match.groupdict()
                break

        # Контекст трассировки из заголовков запроса (traceparent). Нет заголовка — новый трейс.
        parent = propagate.extract(self.headers)
        attributes = {"http.request.method": method, "url.path": url.path}
        if template:
            attributes["http.route"] = template
        started = time.monotonic()
        with tracer.start_as_current_span(f"{method} {template}" if template else method, context=parent,
                                          kind=SpanKind.SERVER, attributes=attributes) as span:
            try:
                status, body = func(request, **params) if func else (404, {"error": "not found"})
            except Exception as error:  # ошибка в коде сервиса: клиенту 500, подробности — в спан и лог
                span.record_exception(error)
                status, body = 500, {"error": "internal error"}
            span.set_attribute("http.response.status_code", status)
            if status >= 500:  # для SERVER-спанов ошибкой считаются только ответы 5xx
                span.set_status(Status(StatusCode.ERROR))
            log("ERROR" if status >= 500 else "INFO", f"{method} {url.path} {status}",
                duration_ms=round((time.monotonic() - started) * 1000))
            self.reply(status, body)

    def reply(self, status, body):
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        try:
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError):
            pass  # клиент не дождался ответа и закрыл соединение


def serve():
    """Запустить HTTP-сервер сервиса. По SIGTERM (docker stop) процесс завершается, а SDK
    при выходе отправляет накопленные спаны."""
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    log("INFO", f"{SERVICE} {VERSION} listening on :{PORT}")
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
