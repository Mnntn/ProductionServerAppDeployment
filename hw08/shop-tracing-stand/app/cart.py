"""cart — корзины пользователей. Хранилище — «Redis» (имитация: данные в памяти и короткая задержка).

  GET /carts/{user}   содержимое корзины:
                      {"user": "u07", "items": [{"product_id": 5, "qty": 2}, ...]}

Корзины заданы заранее и не меняются: у u01 — 1 товар, у u20 — 16.
"""
import random

from opentelemetry import trace

from common import db, route, serve

SIZES = [1, 2, 2, 3, 3, 4, 4, 5, 5, 6, 6, 7, 8, 9, 10, 11, 12, 13, 14, 16]  # товаров у u01 ... u20
CARTS = {
    f"u{number:02d}": [{"product_id": (number * 7 + k * 3) % 40 + 1, "qty": 1 + k % 3} for k in range(size)]
    for number, size in enumerate(SIZES, start=1)
}


@route("GET", "/carts/{user}")
def get_cart(request, user):
    db("GET carts", "redis", f"GET cart:{user}", random.uniform(0.004, 0.008))
    if user not in CARTS:
        return 404, {"error": "unknown user"}
    trace.get_current_span().set_attribute("shop.cart.items", len(CARTS[user]))
    return 200, {"user": user, "items": CARTS[user]}


if __name__ == "__main__":
    serve()
