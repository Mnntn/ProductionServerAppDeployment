"""frontend — витрина магазина, единственный сервис, к которому приходят пользователи.
С вашего компьютера: http://localhost:20780

  GET  /cart/{user}           страница корзины: товары с ценами и последние заказы пользователя;
                              вызывает cart, catalog и orders
  POST /checkout              оформить заказ, тело {"user": "u07"}; вызывает cart и orders
  GET  /product/{product_id}  карточка товара; вызывает catalog
  GET  /healthz               проверка готовности (без трейсов и логов)

Пользователи — от u01 до u20. Чем больше номер, тем больше товаров в корзине:
у u01 — 1 товар, у u20 — 16. Товары — от 1 до 40.
"""
import os
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context

from opentelemetry import trace

from common import call, log, route, serve

CART_URL = os.environ.get("CART_URL", "http://cart:8080")
CATALOG_URL = os.environ.get("CATALOG_URL", "http://catalog:8080")
ORDERS_URL = os.environ.get("ORDERS_URL", "http://orders:8080")


@route("GET", "/")
def index(request):
    return 200, {"service": "frontend",
                 "routes": ["GET /cart/{user}  (u01 ... u20)",
                            "POST /checkout  {\"user\": \"u07\"}",
                            "GET /product/{product_id}  (1 ... 40)"]}


@route("GET", "/cart/{user}")
def cart_page(request, user):
    """Страница корзины: что лежит в корзине, сколько стоит и что пользователь заказывал недавно."""
    span = trace.get_current_span()
    span.set_attribute("shop.user_id", user)

    status, cart = call("cart", "GET", f"{CART_URL}/carts/{user}", route="/carts/{user}")
    if status == 404:
        return 404, {"error": "unknown user"}
    if status != 200:
        return 502, {"error": "cart unavailable"}
    span.set_attribute("shop.cart.items", len(cart["items"]))

    ids = ",".join(str(item["product_id"]) for item in cart["items"])
    # История и цены независимы. В рабочий поток передаём контекст запроса.
    with ThreadPoolExecutor(max_workers=1) as pool:
        history = pool.submit(copy_context().run, call, "orders", "GET",
                              f"{ORDERS_URL}/orders?user={user}&limit=3", route="/orders")
        status, found = call("catalog", "GET", f"{CATALOG_URL}/products?ids={ids}", route="/products")
        if status != 200 or not found:
            return 502, {"error": "catalog unavailable"}
        products = {p["id"]: p for p in found["products"]}
        lines = []
        for item in cart["items"]:
            product = products.get(item["product_id"])
            if not product:
                return 502, {"error": "catalog unavailable"}
            lines.append({"product_id": product["id"], "name": product["name"],
                          "price": product["price"], "qty": item["qty"]})
        status, recent = history.result()
    recent_orders = recent["orders"] if status == 200 and recent else []

    total = sum(line["price"] * line["qty"] for line in lines)
    return 200, {"user": user, "items": lines, "total": total, "recent_orders": recent_orders}


@route("POST", "/checkout")
def checkout(request):
    """Оформление заказа: берём корзину и передаём её в orders."""
    user = (request.json or {}).get("user")
    if not isinstance(user, str):
        return 400, {"error": "body must be {\"user\": \"u01\"}"}
    span = trace.get_current_span()
    span.set_attribute("shop.user_id", user)

    status, cart = call("cart", "GET", f"{CART_URL}/carts/{user}", route="/carts/{user}")
    if status == 404:
        return 404, {"error": "unknown user"}
    if status != 200:
        return 502, {"error": "cart unavailable"}

    status, order = call("orders", "POST", f"{ORDERS_URL}/orders",
                         body={"user": user, "items": cart["items"]}, route="/orders")
    if status != 201 or not order:
        log("ERROR", "checkout failed", user=user, orders_status=status)
        return 502, {"error": "checkout failed, please try again later"}
    span.set_attribute("shop.order_id", order["order_id"])
    return 201, {"order_id": order["order_id"], "amount": order["amount"], "status": "paid"}


@route("GET", "/product/{product_id}")
def product_page(request, product_id):
    status, product = call("catalog", "GET", f"{CATALOG_URL}/products/{product_id}",
                           route="/products/{product_id}")
    if status == 404:
        return 404, {"error": "product not found"}
    if status != 200:
        return 502, {"error": "catalog unavailable"}
    return 200, product


if __name__ == "__main__":
    serve()
