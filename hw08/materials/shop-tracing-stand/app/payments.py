"""payments — платежи. Деньги списывает внешний платёжный провайдер acme-pay (имитация).

  POST /charge   тело {"order_id": "ord-...", "user": "u07", "amount": 1290}
                 200 {"payment_id": "pay-...", "status": "approved"};
                 503 {"error": "payment provider unavailable"}, если провайдер ответил ошибкой.

Как ведёт себя «провайдер» (доли задаются переменными окружения в compose.yaml):
  PROVIDER_3DS_SHARE    доля оплат, которые банк отправляет на проверку 3-D Secure, по умолчанию 0.10;
                        такая проверка длится 1,2–2 с;
  PROVIDER_ERROR_SHARE  доля обращений, на которые провайдер отвечает ошибкой 503, по умолчанию 0.08;
  остальные оплаты проходят за 80–150 мс.
"""
import os
import random
import time
import uuid

from opentelemetry import trace
from opentelemetry.trace import SpanKind, Status, StatusCode

from common import log, route, serve, tracer

THREE_DS_SHARE = float(os.environ.get("PROVIDER_3DS_SHARE", "0.10"))
ERROR_SHARE = float(os.environ.get("PROVIDER_ERROR_SHARE", "0.08"))


class ProviderError(Exception):
    """Платёжный провайдер ответил ошибкой."""


@route("POST", "/charge")
def charge(request):
    data = request.json or {}
    order_id, amount = data.get("order_id"), data.get("amount")
    if not isinstance(order_id, str) or not isinstance(amount, int) or amount < 0:
        return 400, {"error": "body must be {\"order_id\": ..., \"user\": ..., \"amount\": ...}"}
    trace.get_current_span().set_attributes({"shop.order_id": order_id, "shop.payment.amount": amount})

    roll = random.random()
    three_ds = ERROR_SHARE <= roll < ERROR_SHARE + THREE_DS_SHARE
    # Обращение к провайдеру — отдельный CLIENT-спан: в трейсе видно, сколько ждали внешнюю систему.
    with tracer.start_as_current_span("acme-pay authorize", kind=SpanKind.CLIENT, attributes={
            "server.address": "api.acme-pay.example", "peer.service": "acme-pay",
            "shop.payment.3ds": three_ds}) as span:
        if roll < ERROR_SHARE:
            time.sleep(random.uniform(0.020, 0.050))
            error = ProviderError("acme-pay: 503 Service Unavailable")
            span.record_exception(error)  # событие exception с типом и текстом ошибки
            span.set_status(Status(StatusCode.ERROR, str(error)))
        elif three_ds:
            span.add_event("3ds.challenge.started")  # событие: момент внутри спана с атрибутами
            time.sleep(random.uniform(1.2, 2.0))
            span.add_event("3ds.challenge.completed", {"shop.3ds.result": "approved"})
        else:
            time.sleep(random.uniform(0.080, 0.150))

    if roll < ERROR_SHARE:
        log("ERROR", "payment provider error", order_id=order_id, amount=amount, provider="acme-pay",
            provider_status=503)
        return 503, {"error": "payment provider unavailable"}
    payment_id = "pay-" + uuid.uuid4().hex[:8]
    log("INFO", "payment approved", order_id=order_id, amount=amount, payment_id=payment_id, three_ds=three_ds)
    return 200, {"payment_id": payment_id, "status": "approved"}


if __name__ == "__main__":
    serve()
