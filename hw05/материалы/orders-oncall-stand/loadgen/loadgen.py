"""Генератор нагрузки: ~2 запроса в секунду на POST http://orders:8080/orders.

Около 2% запросов намеренно некорректные ({"items": 0}) — сервис отвечает на них 400.
Это ошибка клиента (4xx), а не сервера (5xx).
"""
import json
import random
import signal
import sys
import time
import urllib.error
import urllib.request
from collections import Counter

URL = "http://orders:8080/orders"
PERIOD = 0.5          # целевой интервал между запросами, с (~2 запроса/с)
INVALID_SHARE = 0.02  # доля заведомо некорректных заказов


def send(items):
    """Отправляет заказ и возвращает HTTP-код ответа."""
    request = urllib.request.Request(URL, data=json.dumps({"items": items}).encode(), method="POST",
                                     headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=5) as response:
            return response.status
    except urllib.error.HTTPError as error:  # 4xx и 5xx — это тоже ответ сервиса
        return error.code


def main():
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))  # быстрое завершение по docker stop
    print(f"loadgen: sending ~{1 / PERIOD:.0f} requests/s to {URL}", flush=True)
    total, window = 0, Counter()
    while True:
        started = time.monotonic()
        items = 0 if random.random() < INVALID_SHARE else random.randint(1, 5)
        try:
            code = send(items)
        except OSError:
            time.sleep(1)  # orders ещё не запущен или перезапускается — тихо ждём и пробуем снова
            continue
        total += 1
        window[code] += 1
        if total % 100 == 0:
            codes = ", ".join(f"{c}={n}" for c, n in sorted(window.items()))
            print(f"loadgen: {total} requests sent; last 100 by status: {codes}", flush=True)
            window.clear()
        # Держим темп: время ответа входит в период, плюс небольшой случайный разброс.
        time.sleep(max(0.0, PERIOD + random.uniform(-0.05, 0.05) - (time.monotonic() - started)))


if __name__ == "__main__":
    main()
