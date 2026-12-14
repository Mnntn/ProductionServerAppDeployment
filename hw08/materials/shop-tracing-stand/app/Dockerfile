# Образ для пяти сервисов магазина: Python 3.12 и OpenTelemetry SDK.
# Код сервисов в образ не копируется: compose.yaml подключает папку app/ в /app,
# поэтому после правки кода достаточно перезапустить контейнер (docker compose restart <сервис>).
FROM python:3.12.16-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1

COPY requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt

WORKDIR /app
