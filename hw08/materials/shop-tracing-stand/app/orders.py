"""orders — заказы. Хранилище — «Postgres» (имитация: данные в памяти и задержка).

  POST /orders                    создать заказ, тело {"user": "u07", "items": [{"product_id": 5, "qty": 2}, ...]}:
                                    1) цены всех товаров — одним запросом к catalog;
                                    2) списание денег — запрос к payments;
                                    3) сохранение заказа в базе.
                                  Успех — 201 {"order_id": ..., "amount": ...}; ошибка оплаты — 502.
  GET  /orders?user=u07&limit=3   последние заказы пользователя (самые новые — первыми).
"""
import http.client
import json
import os
import random
import threading
import time
import urllib.parse
import uuid

from opentelemetry import trace

from common import call, db, log, route, serve

CATALOG_URL = os.environ.get("CATALOG_URL", "http://catalog:8080")
PAYMENTS_URL = os.environ.get("PAYMENTS_URL", "http://payments:8080")

_orders = {}  # user -> заказы, новые в конце; в настоящем сервисе это таблица в базе
_orders_lock = threading.Lock()


def charge(order_id, user, amount):
    """Списать деньги через сервис payments. Возвращает (код ответа, JSON-тело) или (None, None).

    Для платежей здесь свой маленький клиент поверх http.client, а не общий call() из common.py:
    его написали отдельно, «чтобы было побыстрее и без лишних обёрток».
    """
    target = urllib.parse.urlsplit(PAYMENTS_URL)
    body = json.dumps({"order_id": order_id, "user": user, "amount": amount})
    headers = {"Content-Type": "application/json"}
    connection = http.client.HTTPConnection(target.hostname, target.port or 80, timeout=5)
    try:
        connection.request("POST", "/charge", body=body, headers=headers)
        response = connection.getresponse()
        return response.status, json.loads(response.read() or b"null")
    except (OSError, ValueError):
        return None, None
    finally:
        connection.close()


def parse_items(items):
    """Проверить список товаров из тела запроса. Возвращает список или None."""
    if not isinstance(items, list) or not 1 <= len(items) <= 100:
        return None
    for item in items:
        if not (isinstance(item, dict) and isinstance(item.get("product_id"), int)
                and isinstance(item.get("qty"), int) and item["qty"] > 0):
            return None
    return items


@route("POST", "/orders")
def create_order(request):
    data = request.json or {}
    user, items = data.get("user"), parse_items(data.get("items"))
    if not isinstance(user, str) or items is None:
        return 400, {"error": "body must be {\"user\": ..., \"items\": [{\"product_id\": ..., \"qty\": ...}]}"}
    span = trace.get_current_span()
    order_id = "ord-" + uuid.uuid4().hex[:8]
    span.set_attributes({"shop.user_id": user, "shop.order_id": order_id})

    # 1. Цены всех товаров — одним запросом к каталогу.
    ids = ",".join(str(item["product_id"]) for item in items)
    status, found = call("catalog", "GET", f"{CATALOG_URL}/products?ids={ids}", route="/products")
    if status != 200 or not found:
        return 502, {"error": "catalog unavailable"}
    prices = {product["id"]: product["price"] for product in found["products"]}
    amount = sum(prices.get(item["product_id"], 0) * item["qty"] for item in items)
    span.set_attribute("shop.order.amount", amount)

    # 2. Оплата.
    status, payment = charge(order_id, user, amount)
    if status != 200 or not payment:
        log("ERROR", "order failed: payment error", order_id=order_id, user=user, payments_status=status)
        return 502, {"error": "payment failed"}

    # 3. Сохранить заказ.
    db("INSERT orders", "postgresql", "INSERT INTO orders (id, user_id, amount) VALUES ($1, $2, $3)",
       random.uniform(0.010, 0.020))
    with _orders_lock:
        history = _orders.setdefault(user, [])
        history.append({"order_id": order_id, "amount": amount, "created_at": round(time.time())})
        del history[:-20]  # храним 20 последних заказов пользователя
    log("INFO", "order created", order_id=order_id, user=user, amount=amount, payment_id=payment.get("payment_id"))
    return 201, {"order_id": order_id, "amount": amount}


@route("GET", "/orders")
def recent_orders(request):
    user = request.query.get("user", "")
    limit = request.query.get("limit", "3")
    limit = min(int(limit), 20) if limit.isdigit() else 3
    db("SELECT orders", "postgresql",
       "SELECT id, amount, created_at FROM orders WHERE user_id = $1 ORDER BY created_at DESC LIMIT $2",
       random.uniform(0.030, 0.050))
    with _orders_lock:
        orders = list(reversed(_orders.get(user, [])))[:limit]
    return 200, {"user": user, "orders": orders}


if __name__ == "__main__":
    serve()
