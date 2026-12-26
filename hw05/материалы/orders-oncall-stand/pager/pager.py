"""«Пейджер» дежурного: принимает вебхуки от Grafana и показывает их на веб-странице.

  POST /notify             сюда Grafana отправляет уведомления (контакт-пойнт seminar-webhook)
  GET  /                   страница со списком уведомлений (новые сверху)
  GET  /api/notifications  тот же список в JSON

Уведомления хранятся только в памяти: после перезапуска контейнера список пуст.
"""
import html
import json
import signal
import sys
import threading
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

MAX_NOTIFICATIONS = 200
notifications = []  # новые — в начале списка
lock = threading.Lock()

PAGE_HEAD = """<!doctype html>
<html lang="ru"><head><meta charset="utf-8"><meta http-equiv="refresh" content="5">
<title>Пейджер дежурного</title>
<style>
  body { font-family: system-ui, sans-serif; margin: 24px; color: #222; }
  table { border-collapse: collapse; width: 100%; }
  th, td { border: 1px solid #ccc; padding: 6px 8px; text-align: left; vertical-align: top; font-size: 14px; }
  th { background: #f2f2f2; }
  .firing { background: #c62828; color: #fff; font-weight: bold; }
  .resolved { background: #2e7d32; color: #fff; font-weight: bold; }
  .empty { padding: 16px; background: #f7f7f7; border: 1px dashed #bbb; }
  small { color: #666; }
</style></head><body>
<h1>Пейджер дежурного</h1>
<p>Уведомления от Grafana (контакт-пойнт <code>seminar-webhook</code>). Новые сверху, страница обновляется каждые 5 секунд.</p>
"""

PAGE_TAIL = """<script>
  // Показываем время получения ещё и в часовом поясе браузера.
  document.querySelectorAll("[data-utc]").forEach(function (el) {
    el.textContent = "у вас: " + new Date(el.dataset.utc).toLocaleString();
  });
</script>
</body></html>
"""


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def summarize(payload):
    """Оставляет из вебхука Grafana только то, что нужно дежурному."""
    alerts = []
    for alert in payload.get("alerts") or []:
        alerts.append({
            "alertname": (alert.get("labels") or {}).get("alertname"),
            "status": alert.get("status"),
            "startsAt": alert.get("startsAt"),
            "endsAt": alert.get("endsAt"),
            "valueString": alert.get("valueString"),
            "summary": (alert.get("annotations") or {}).get("summary"),
        })
    return {"received_at": utc_now(), "status": payload.get("status"), "alerts": alerts}


def render_page():
    with lock:
        items = list(notifications)
    if not items:
        body = ('<p class="empty">Пока не получено ни одного уведомления. Когда правило алертинга в Grafana '
                'сработает (или вернётся в норму), Grafana отправит вебхук на контакт-пойнт '
                '<code>seminar-webhook</code>, и он появится здесь.</p>')
        return PAGE_HEAD + body + PAGE_TAIL
    rows = []
    for n in items:
        received = (f'{html.escape(n["received_at"].replace("T", " ").replace("Z", " UTC"))}'
                    f'<br><small data-utc="{html.escape(n["received_at"])}"></small>')
        for a in n["alerts"] or [{}]:
            status = a.get("status") or n["status"] or "?"
            ends = a.get("endsAt") or ""
            if ends.startswith("0001-"):  # у активного алерта Grafana присылает «нулевое» время окончания
                ends = "— (ещё активен)"
            cells = [a.get("alertname"), a.get("startsAt"), ends, a.get("valueString"), a.get("summary")]
            rows.append(f'<tr><td>{received}</td><td class="{html.escape(status)}">{html.escape(status)}</td>'
                        + "".join(f"<td>{html.escape(str(c or '—'))}</td>" for c in cells) + "</tr>")
    table = ("<p>Всего уведомлений: " + str(len(items)) + "</p><table><tr>"
             "<th>Получено (UTC)</th><th>Статус</th><th>Правило (alertname)</th><th>Начало (startsAt)</th>"
             "<th>Окончание (endsAt)</th><th>Значение</th><th>Описание (summary)</th></tr>"
             + "\n".join(rows) + "</table>")
    return PAGE_HEAD + table + PAGE_TAIL


class Handler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass  # не засоряем вывод access-логом: печатаем только сводку по каждому уведомлению

    def send_body(self, status, data, content_type):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def send_json(self, status, obj):
        self.send_body(status, json.dumps(obj, ensure_ascii=False, indent=2).encode("utf-8"),
                       "application/json; charset=utf-8")

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path == "/":
            self.send_body(200, render_page().encode("utf-8"), "text/html; charset=utf-8")
        elif path == "/api/notifications":
            with lock:
                self.send_json(200, list(notifications))
        else:
            self.send_json(404, {"error": "not found"})

    def do_POST(self):
        if self.path.split("?", 1)[0] != "/notify":
            return self.send_json(404, {"error": "not found"})
        try:
            length = int(self.headers.get("Content-Length") or 0)
            payload = json.loads(self.rfile.read(length))
        except ValueError:
            return self.send_json(400, {"error": "body must be JSON"})
        if not isinstance(payload, dict):
            return self.send_json(400, {"error": "body must be a JSON object"})
        entry = summarize(payload)
        with lock:
            notifications.insert(0, entry)
            del notifications[MAX_NOTIFICATIONS:]
        names = ", ".join(sorted({str(a["alertname"]) for a in entry["alerts"]})) or "-"
        print(f'pager: {entry["received_at"]} {str(entry["status"]).upper()} '
              f'{names} (alerts: {len(entry["alerts"])})', flush=True)
        self.send_json(200, {"ok": True})


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))  # быстрое завершение по docker stop
    print("pager: listening on :8080, waiting for Grafana webhooks on POST /notify", flush=True)
    ThreadingHTTPServer(("0.0.0.0", 8080), Handler).serve_forever()
