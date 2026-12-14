# Стенд «Магазин с трассировкой»

Курс «Промышленное развёртывание серверных приложений», семинар 7.

## Что это

На стенде работает учебный интернет-магазин из пяти сервисов на Python. Каждый сервис с помощью
OpenTelemetry SDK записывает спаны (span) — отрезки работы: «обработал запрос», «сходил в соседний
сервис», «сделал запрос к базе». Спаны уходят в OpenTelemetry Collector, а из него — в Jaeger, где
трейсы (trace) можно искать и рассматривать. Генератор нагрузки `loadgen` всё время ходит в магазин,
поэтому трейсы появляются сразу после запуска.

```
                       вы: curl, браузер
                              |
  +---------+   ~4 запроса/с  v
  | loadgen | -------------> +----------+
  +---------+                | frontend |   витрина, 127.0.0.1:20780
                             +----------+
                  +---------------+---------------+
                  |               |               |
                  v               v               v
             +--------+     +-----------+     +--------+
             |  cart  |     |  catalog  | <-- | orders |
             +--------+     +-----------+     +--------+
                                                  |
                                                  v
                                            +----------+
                                            | payments | --> acme-pay (имитация)
                                            +----------+

  все пять сервисов          +----------------+               +--------+
  -- спаны, OTLP/HTTP -->    | otel-collector | --OTLP/gRPC-> | Jaeger |  127.0.0.1:20786
                             +----------------+               +--------+
                             метрики: 127.0.0.1:20788
```

Сервисы магазина:

| Сервис | Что делает | Кого вызывает |
|---|---|---|
| `frontend` | витрина: страница корзины, оформление заказа, карточка товара | `cart`, `catalog`, `orders` |
| `cart` | корзины пользователей («Redis» — имитация) | — |
| `catalog` | названия и цены товаров («Postgres» — имитация) | — |
| `orders` | заказы: считает сумму, списывает деньги, сохраняет заказ | `catalog`, `payments` |
| `payments` | платежи через внешнего провайдера acme-pay (имитация) | — |

Базы данных и провайдер платежей не настоящие: сервис просто ждёт столько, сколько длился бы
запрос, и записывает об этом спан. Для трассировки разницы нет.

Что лежит в папке:

| Файл | Что это |
|---|---|
| `compose.yaml` | описание всех контейнеров стенда |
| `app/common.py` | общий код сервисов: настройка OpenTelemetry SDK, HTTP-сервер, вызов соседних сервисов `call()`, логи |
| `app/frontend.py`, `app/cart.py`, `app/catalog.py`, `app/orders.py`, `app/payments.py` | пять сервисов магазина |
| `app/Dockerfile`, `app/requirements.txt` | образ сервисов: Python 3.12 и пакеты OpenTelemetry (версии закреплены) |
| `loadgen/loadgen.py` | генератор нагрузки |
| `loadgen/stats.py` | замер объёма трейсов (запускается через `scripts/stats.sh`) |
| `otel-collector/config.yaml` | конфигурация OpenTelemetry Collector |
| `jaeger/config.yaml` | конфигурация Jaeger |
| `scripts/setup.sh` | запуск стенда с проверками |
| `scripts/stats.sh` | замер: сколько спанов collector принял и сколько отправил в Jaeger |
| `scripts/teardown.sh` | удаление стенда |

## Требования

- Docker: Docker Desktop (macOS, Windows), Colima (macOS) или Docker Engine (Linux). Подходят и Mac
  на Apple Silicon, и обычные x86-64.
- Docker Compose v2 (команда `docker compose`, версия 2.20 или новее — `docker compose version`;
  подходит и Compose 5.x). В Docker Desktop он уже есть, в Linux — пакет `docker-compose-plugin`.
  Colima: `brew install docker-compose`, затем в `~/.docker/config.json` строка
  `"cliPluginsExtraDirs": ["/opt/homebrew/lib/docker/cli-plugins"]` (на Mac с Intel не нужна). Если у вас
  только отдельная программа `docker-compose`, скрипты стенда работают и с ней, а в командах этого README
  и руководства пишите `docker-compose` вместо `docker compose`. Старый Compose v1 (`docker-compose` 1.x
  из пакетов Ubuntu) не подходит.
- **Windows**: Docker Desktop с WSL 2. Все команды выполняйте в терминале WSL (Ubuntu), а папку стенда
  держите внутри WSL, например `~/hse/shop-tracing-stand`, а не на диске `C:` (`/mnt/c/...`).
  В Docker Desktop включите Settings → Resources → WSL integration для своего дистрибутива.
- Для Docker выделено **не меньше 2 ГБ памяти** и 2 CPU (Docker Desktop: Settings → Resources).
  Windows с WSL 2: ползунка памяти в Settings → Resources нет — память задаёт сама WSL: строка
  `memory=2GB` в разделе `[wsl2]` файла `%UserProfile%\.wslconfig`, затем `wsl --shutdown` в PowerShell
  и снова запустите Docker Desktop. Сам стенд под нагрузкой занимает около 0,3 ГБ памяти и в среднем
  0,15–0,2 CPU, в пиках до 0,7 CPU (замер на Mac с Apple Silicon); лимиты его контейнеров в сумме —
  около 1,9 ГБ.
- Около **1,2 ГБ свободного места** на диске (замер: образы ≈ 0,9 ГБ и кэш сборки ≈ 0,2 ГБ).
  Скачивается ≈ 200–220 МБ образов
  (`python:3.12.16-slim`, `otel/opentelemetry-collector-contrib:0.165.0`, `jaegertracing/jaeger:2.23.0`)
  и несколько мегабайт пакетов Python при сборке образа сервисов.
- Свободные порты на 127.0.0.1: 20780, 20786, 20788.
- Команды `bash` и `curl` (в macOS, Linux и WSL они уже есть).
- Интернет — только для первого запуска (скачать образы и пакеты).

## Первый запуск

Распакуйте стенд внутри домашней папки (например, `~/hse`): Colima по умолчанию открывает контейнерам
только домашнюю папку, иначе смонтированные файлы окажутся пустыми. В Windows работайте внутри WSL
(`~/…`), а не в `/mnt/c/…`.

Откройте терминал в папке стенда (`shop-tracing-stand`) и выполните:

```bash
bash scripts/setup.sh
```

Скрипт проверит Docker, свободные порты и память, соберёт образ сервисов, скачает остальные образы,
запустит контейнеры, дождётся их готовности и проверит, что магазин отвечает, а трейсы доходят до
Jaeger. Первый запуск занимает 1–3 минуты в зависимости от интернета (замер: 80 с), запуск
после `docker compose stop` — около 30 с. В конце будет:

```
==> Стенд готов за ... с
    Магазин (frontend):  http://localhost:20780/cart/u01
    Jaeger:              http://localhost:20786
    Метрики collector:   http://localhost:20788/metrics
```

Повторный запуск `bash scripts/setup.sh` безопасен: он ничего не удаляет, только запускает то, что
остановлено, и пересоздаёт контейнеры, чьё описание в `compose.yaml` изменилось.

Без скрипта то же самое: `docker compose up -d --wait` (образ сервисов соберётся сам, если его ещё нет).

## Адреса

| Компонент | Адрес |
|---|---|
| Магазин (`frontend`) | http://localhost:20780 |
| Jaeger (поиск и просмотр трейсов) | http://localhost:20786 |
| Метрики `otel-collector` | http://localhost:20788/metrics |

Логинов и паролей нет. Если `localhost` не открывается, используйте `127.0.0.1`.

API магазина (`frontend`):

- `GET /cart/{user}` — страница корзины: товары с ценами и последние заказы пользователя.
  Пользователи — от `u01` до `u20`; чем больше номер, тем больше товаров в корзине: у `u01` — 1, у `u20` — 16.
- `POST /checkout` с телом `{"user": "u07"}` — оформить заказ из корзины. Успех — `201`; если платёж
  не прошёл — `502`.
- `GET /product/{product_id}` — карточка товара, товары — от 1 до 40.

Все сервисы отвечают JSON и пишут логи JSON-строками; в каждой строке есть `trace_id` и `span_id`.

## Быстрая самопроверка

1. `docker compose ps` — 8 контейнеров `Up`: у `frontend`, `cart`, `catalog`, `orders`, `payments`,
   `jaeger` — `(healthy)`, у `otel-collector` и `loadgen` — просто `Up`.
2. `curl -s http://127.0.0.1:20780/cart/u01` — JSON с полями `items`, `total`, `recent_orders`.
3. Jaeger → http://localhost:20786: в списке **Service** есть `cart`, `catalog`, `frontend`, `orders`,
   `payments`. Выберите `frontend` и нажмите **Find Traces** — справа появится список трейсов.
4. `docker compose logs loadgen --tail 3` — раз в 30 секунд генератор печатает сводку: сколько запросов
   каждого вида и за сколько они выполнялись (p50, p95). После перезапуска сервиса в сводке ненадолго
   появляется «без ответа: N» — это запросы, пришедшиеся на перезапуск.
5. `curl -s http://127.0.0.1:20788/metrics | grep '^otelcol_receiver_accepted_spans'` — повторите через
   несколько секунд: число растёт (collector принимает спаны).
6. `bash scripts/stats.sh 20` — через 20 секунд покажет, сколько спанов collector принял и сколько
   отправил в Jaeger. Спаны уходят пачками, поэтому в коротком окне «отправлено» бывает чуть больше
   100 %.

## Как устроены логи, код и конфигурация

- Логи сервиса: `docker compose logs orders --tail 20`. Без префикса с именем контейнера:
  `docker compose logs --no-log-prefix orders`. Логи всех пяти сервисов вместе:
  `docker compose logs --no-log-prefix frontend cart catalog orders payments`.
- Код сервисов (`app/*.py`) подключён в контейнеры как папка, а не скопирован в образ. После правки
  файла достаточно перезапустить сервис: `docker compose restart orders`. Пересобирать образ не нужно.
  Если сервис не поднялся, причина (например, ошибка в Python) — в `docker compose logs orders --tail 30`.
- Конфигурация collector — `otel-collector/config.yaml`. После правки: `docker compose restart otel-collector`,
  затем `docker compose logs otel-collector --tail 20`: если в конфигурации ошибка, collector напишет
  причину и будет перезапускаться (`Restarting` в `docker compose ps`).
- Перед правкой полезно сохранить исходный файл: `cp app/orders.py app/orders.py.orig`.
- Нагрузку можно остановить и вернуть: `docker compose stop loadgen`, `docker compose start loadgen`.

## Windows

- Работайте в терминале WSL (Ubuntu), а не в PowerShell: скрипты стенда написаны для bash.
- Браузер в Windows открывает адреса стенда как обычно: http://localhost:20786.
- Если папку стенда копировали через Windows, у скриптов могли появиться окончания строк Windows (CRLF).
  Признак — ошибка вида `$'\r': command not found`. Исправление: `sed -i 's/\r$//' scripts/*.sh`.

## Остановка и сброс

```bash
docker compose stop                # остановить контейнеры (освободить память и CPU)
docker compose start               # запустить снова
bash scripts/teardown.sh           # удалить контейнеры, сеть, том jaeger и собранный образ сервисов
bash scripts/teardown.sh --images  # то же и удалить скачанные образы
```

Кэш сборки образа (≈ 0,2 ГБ) остаётся в Docker; освободить место: `docker builder prune` (очищает
кэш сборки всех проектов).

Jaeger хранит трейсы только в памяти, причём последние 5000: при нагрузке по умолчанию это примерно
15–20 минут, а после задания 3 (хвостовое сэмплирование) — больше двух часов. После остановки или перезапуска контейнера `jaeger` трейсов в нём нет — новые
появятся через несколько секунд. Ваши правки в `app/` и `otel-collector/` не теряются ни при
остановке, ни при удалении стенда: это обычные файлы в папке.

## Если что-то не работает

Общие команды: `docker compose ps` (состояние), `docker compose logs <сервис> --tail 50` (логи
контейнера), `docker compose restart <сервис>` (перезапуск).

**Порт занят.** Ошибка вида `Bind for 127.0.0.1:20786 failed: port is already allocated` или
`address already in use`. Найдите, кто занял порт: macOS/Linux — `lsof -iTCP:20786 -sTCP:LISTEN`,
Windows — `netstat -ano | findstr :20786`. Остановите ту программу или поменяйте левую часть порта
в `compose.yaml` (например, `"127.0.0.1:20787:16686"`) и открывайте новый адрес. После смены порта
запускайте стенд командой `docker compose up -d --wait`: `scripts/setup.sh` рассчитан на стандартные
порты 20780, 20786 и 20788 и может завершиться ошибкой, хотя стенд работает.

**Нет команды `docker compose` или она старая.** Обновите Docker Desktop. В Linux установите пакет
`docker-compose-plugin` из репозитория Docker, в Colima — `brew install docker-compose` (см. «Требования»).
Версию покажет `docker compose version` (или `docker-compose version`).

**`toomanyrequests` при скачивании образа.** Docker Hub ограничивает скачивания без входа: 100 за 6 часов
с одного IP-адреса (после `docker login` с бесплатной учётной записью — 200). Выполните `docker login`,
подождите или смените сеть; в аудитории весь класс выходит в интернет с одного адреса, поэтому стенд
поднимают дома.

**Образ сервисов не собирается** (ошибка на шаге `pip install`). Нужен доступ к PyPI. Если вы за
прокси, настройте его для Docker (Docker Desktop: Settings → Resources → Proxies) и повторите
`bash scripts/setup.sh`.

**Сервис магазина не запускается** (`Restarting` или `unhealthy` в `docker compose ps`). Смотрите
`docker compose logs <сервис> --tail 30`:
- `can't open file '/app/frontend.py'` — Docker не видит папку стенда. С Colima папка должна лежать
  внутри домашней папки (`~`): Colima по умолчанию открывает контейнерам только её. В Windows держите
  папку внутри WSL (см. «Требования»);
- `Traceback ...` после вашей правки — ошибка в коде: исправьте файл и выполните `docker compose restart <сервис>`.

**otel-collector перезапускается после правки конфигурации.** `docker compose logs otel-collector --tail 30`
покажет ошибку разбора: `Error: failed to get config: cannot unmarshal the configuration` и ниже —
причину. Примеры:
- `'processors' unknown type: "tail_samplng"` — опечатка в имени процессора;
- `'tailsamplingprocessor.Config' has invalid keys: decision_wiat` — опечатка в имени поля;
- `found character that cannot start any token` — табуляция вместо пробелов;
- `did not find expected '-' indicator` — неверный отступ;
- `expected type 'int64', got unconvertible type 'string'` — число записано в кавычках.

Исправьте и снова
`docker compose restart otel-collector`. Если сообщение `permission denied` — выполните
`chmod -R a+rX otel-collector jaeger` и перезапустите. В Linux с SELinux (Fedora, RHEL) `permission denied`
на файлах стенда бывает и при верных правах: добавьте к папкам в `compose.yaml` метку `z`
(`sed -i 's/:ro$/:ro,z/' compose.yaml`) и выполните `bash scripts/setup.sh`.

**В Jaeger нет трейсов или нет нужного сервиса.**
- Обновите страницу: список **Service** заполняется при загрузке.
- Проверьте **Lookback** (за какой период искать) — например, «Last 15 minutes».
- Спаны отправляются раз в секунду, поэтому свежий запрос появляется в Jaeger через 1–3 секунды.
- Collector работает и принимает спаны: `docker compose ps otel-collector` и
  `docker compose logs otel-collector --tail 30` (без ошибок экспорта в Jaeger).
- Нагрузка идёт: `docker compose ps loadgen` в состоянии `Up`.

**Jaeger по ссылке на трейс пишет `Failed to fetch trace …: 404 Not Found: No traces found`.** Трейс мог вытесниться (Jaeger хранит последние
5000), а если в collector настроено сэмплирование — он мог быть не сохранён вовсе.

**После сна ноутбука странное время у спанов.** Часы виртуальной машины Docker могли отстать:
сравните `docker run --rm python:3.12.16-slim date -u` с реальным временем UTC. Помогает перезапуск:
Colima — `colima restart`, Docker Desktop — перезапустите его, Windows — `wsl --shutdown` в PowerShell,
затем снова запустите Docker Desktop.
