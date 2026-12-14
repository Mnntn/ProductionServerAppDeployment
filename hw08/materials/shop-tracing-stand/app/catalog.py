"""catalog — каталог товаров: названия и цены. Хранилище — «Postgres» (имитация: данные в памяти
и задержка, как у запроса к базе).

  GET /products/{product_id}   один товар: {"id": 5, "name": "...", "price": 590}
                               (один запрос к базе, 25–35 мс)
  GET /products?ids=1,5,7      несколько товаров одним запросом (до 100 штук): {"products": [...]}
                               (один запрос к базе, 30–40 мс и ещё 1 мс на каждый товар)

Цены — в рублях.
"""
import random

from opentelemetry import trace

from common import db, route, serve

NAMES_AND_PRICES = [
    ("Кружка", 390), ("Футболка", 1290), ("Толстовка", 3490), ("Кепка", 990), ("Носки, 3 пары", 590),
    ("Рюкзак", 4990), ("Термос", 1790), ("Блокнот", 450), ("Ручка", 190), ("Наклейки", 150),
    ("Зонт", 1990), ("Шарф", 1490), ("Перчатки", 1190), ("Бутылка для воды", 890), ("Чехол для ноутбука", 2490),
    ("Коврик для мыши", 690), ("Наушники", 5990), ("Зарядное устройство", 1590), ("Кабель USB-C", 490),
    ("Внешний аккумулятор", 2990), ("Настольная лампа", 3290), ("Подставка для ноутбука", 2190),
    ("Клавиатура", 6490), ("Мышь", 2390), ("Веб-камера", 4490), ("Колонка", 3990), ("Флешка 64 ГБ", 890),
    ("SSD 1 ТБ", 8990), ("Монитор 24 дюйма", 15990), ("Кресло", 18990), ("Стикеры для клавиатуры", 290),
    ("Органайзер для кабелей", 590), ("Сумка-шопер", 790), ("Значок", 120), ("Магнит", 150),
    ("Пазл, 1000 деталей", 1190), ("Настольная игра", 2690), ("Книга о наблюдаемости", 1890), ("Плед", 2790),
    ("Подушка", 1390),
]
PRODUCTS = {number: {"id": number, "name": name, "price": price}
            for number, (name, price) in enumerate(NAMES_AND_PRICES, start=1)}


@route("GET", "/products/{product_id}")
def get_product(request, product_id):
    db("SELECT products", "postgresql", "SELECT id, name, price FROM products WHERE id = $1",
       random.uniform(0.025, 0.035))
    product = PRODUCTS.get(int(product_id)) if product_id.isdigit() else None
    if product is None:
        return 404, {"error": "product not found"}
    return 200, product


@route("GET", "/products")
def get_products(request):
    try:
        ids = [int(part) for part in request.query.get("ids", "").split(",") if part]
    except ValueError:
        return 400, {"error": "ids must be a comma-separated list of numbers"}
    if not 1 <= len(ids) <= 100:
        return 400, {"error": "ids: from 1 to 100 numbers"}
    trace.get_current_span().set_attribute("shop.products.requested", len(ids))
    db("SELECT products", "postgresql", "SELECT id, name, price FROM products WHERE id = ANY($1)",
       random.uniform(0.030, 0.040) + 0.001 * len(ids))
    return 200, {"products": [PRODUCTS[number] for number in ids if number in PRODUCTS]}


if __name__ == "__main__":
    serve()
