# Стенд «Дежурство по сервису заказов»

Курс «Промышленное развёртывание серверных приложений», семинар 5.

## Что это

На стенде работает маленький сервис заказов `orders` и всё, что нужно дежурному:
метрики (Prometheus), дашборды и алерты (Grafana), «пейджер», куда приходят уведомления,
и логи (Filebeat → Elasticsearch → Kibana). Генератор нагрузки `loadgen` всё время
создаёт заказы, поэтому графики и логи «живые» сразу после запуска.

```
                             вы: curl, браузер
                                    |
  +---------+  POST /orders    +----v-----+
  | loadgen | ---------------> |  orders  |   сервис заказов
  +---------+  ~2 запроса/с    +----------+
                                  ^      |
         GET /metrics             |      |  JSON-строки в файл
         (Prometheus сам          |      |  /logs/orders.jsonl
          забирает раз в 5 с)     |      v
                        +------------+  +----------+
                        | Prometheus |  | Filebeat |
                        +------------+  +----------+
                                  ^      |
         запросы PromQL           |      |  отправляет события
                                  |      v
                        +------------+  +---------------+
                        |  Grafana   |  | Elasticsearch |
                        +------------+  +---------------+
                                  |      ^
         вебхук POST /notify      |      |  поиск, Discover,
         (сработал алерт)         v      |  Dev Tools
                        +------------+  +----------+
                        |   pager    |  |  Kibana  |
                        +------------+  +----------+

                      метрики и алерты   логи
```

Что лежит в папке:

| Файл | Что это |
|---|---|
| `compose.yaml` | описание всех контейнеров стенда |
| `orders/orders.py` | сервис заказов (Python, только стандартная библиотека) |
| `loadgen/loadgen.py` | генератор нагрузки |
| `pager/pager.py` | «пейджер»: принимает вебхуки Grafana и показывает их на странице |
| `prometheus/prometheus.yml` | что и как часто собирает Prometheus |
| `grafana/provisioning/` | источник данных Prometheus, контакт-пойнт и политика уведомлений |
| `filebeat/filebeat.yml` | откуда Filebeat читает логи и куда отправляет |

## Требования

- Docker с Compose v2 (команда `docker compose`): Docker Desktop (macOS, Windows),
  Colima (macOS) или Docker Engine (Linux). Подходят и Mac на Apple Silicon (M1–M4), и обычные x86-64.
- Для Docker выделено **не меньше 4 ГБ памяти**. Docker Desktop: Settings → Resources → Memory.
  Colima по умолчанию даёт только 2 ГБ, запускайте так: `colima start --cpu 2 --memory 4`
  (если Colima уже запущена — сначала `colima stop`).
- Около **7 ГБ свободного места** на диске: скачивается ≈ 1,7–1,9 ГБ образов, распакованные они занимают
  4,5–6 ГБ, плюс данные стенда.
- Свободные порты на 127.0.0.1: 28080, 28090, 29090, 23000, 25601, 29200.
- Интернет — только для первого скачивания образов.

## Первый запуск

Откройте терминал в папке стенда (`orders-oncall-stand`) и выполните:

```bash
docker compose pull     # скачать образы (один раз, ≈ 1,7–1,9 ГБ)
docker compose up -d    # запустить стенд в фоне
docker compose ps       # посмотреть состояние контейнеров
```

`docker compose up -d` дожидается готовности Elasticsearch, поэтому может «думать» до минуты.
Затем подождите, пока Kibana станет `(healthy)` в выводе `docker compose ps` — обычно это
ещё 1–2 минуты (на медленном ноутбуке дольше). В итоге у `orders`, `pager`, `prometheus`,
`grafana`, `elasticsearch`, `kibana` должно быть `Up ... (healthy)`, у `loadgen` и `filebeat` — просто `Up`.

## Адреса и учётные данные

| Компонент | Адрес | Логин / пароль |
|---|---|---|
| Сервис заказов `orders` | http://localhost:28080 | — |
| Пейджер дежурного | http://localhost:28090 | — |
| Prometheus | http://localhost:29090 | — |
| Grafana | http://localhost:23000 | `admin` / `seminar-local` |
| Kibana | http://localhost:25601 | — (без авторизации) |
| Elasticsearch (API) | http://localhost:29200 | — (без авторизации) |

Если `localhost` не открывается, используйте `127.0.0.1` (например, http://127.0.0.1:23000).

API сервиса `orders`:

- `POST /orders` с телом `{"items": N}`, где N — целое от 1 до 10. Успех — `201` и
  `{"order_id": ..., "request_id": ..., "status": "paid"}`; некорректный запрос — `400`.
  Заголовок `X-Request-ID` можно передать свой, иначе сервис сгенерирует его сам; он всегда
  возвращается в ответе (и в заголовке, и в JSON) и попадает во все строки лога этого запроса.
- `GET /ready` — проверка готовности; `GET /metrics` — метрики для Prometheus.
- `POST /fault/on` и `POST /fault/off` — учебная неисправность. Вызывайте их, **только когда
  об этом попросит преподаватель**.

Что уже настроено: в Grafana — источник данных Prometheus, контакт-пойнт `seminar-webhook`
(вебхук на пейджер) и политика уведомлений. Дашборды и правила алертинга вы создадите сами на семинаре.
Логи сервиса лежат в Elasticsearch в индексах `filebeat-*`.

## Быстрая самопроверка

1. `docker compose ps` — все 8 контейнеров `Up`, шесть из них `(healthy)`.
2. `curl http://127.0.0.1:28080/ready` → `{"ready": true}`.
3. Создайте заказ — в ответе код `201` и заголовок `X-Request-ID`:
   ```bash
   curl -i -X POST http://127.0.0.1:28080/orders -H "Content-Type: application/json" -d '{"items": 2}'
   ```
4. `curl -s http://127.0.0.1:28080/metrics | grep orders_requests_total` — повторите через
   несколько секунд: счётчик с `code="201"` растёт.
5. Prometheus → http://localhost:29090/targets: цели `orders` и `prometheus` в состоянии `UP`.
6. Grafana → http://localhost:23000, войдите как `admin` / `seminar-local`.
   Connections → Data sources → Prometheus → кнопка **Test** внизу страницы: сообщение об успешном подключении.
7. Пейджер → http://localhost:28090: «Пока не получено ни одного уведомления».
8. Логи доходят до Elasticsearch: `curl -s "http://127.0.0.1:29200/filebeat-*/_count"` —
   число `count` растёт. Kibana открывается на http://localhost:25601.

## Windows PowerShell

- В Windows PowerShell `curl` — это псевдоним `Invoke-WebRequest` с другими параметрами.
  Пишите **`curl.exe`** (он встроен в Windows 10/11): `curl.exe http://127.0.0.1:28080/ready`.
- Кавычки внутри JSON в Windows PowerShell 5.1 нужно экранировать:
  ```powershell
  curl.exe -i -X POST http://127.0.0.1:28080/orders -H "Content-Type: application/json" -d '{\"items\": 2}'
  ```
  В PowerShell 7.3 и новее экранирование не нужно: `-d '{"items": 2}'`.
- Вместо `| grep ...` используйте `| Select-String ...`, например:
  `curl.exe -s http://127.0.0.1:28080/metrics | Select-String orders_requests_total`.
- В Git Bash (ставится вместе с Git for Windows) команды из этого файла работают без изменений.

## Остановка и сброс

```bash
docker compose down      # остановить и удалить контейнеры; данные сохраняются
docker compose up -d     # запустить снова — дашборды, алерты, логи и метрики на месте
docker compose down -v   # полный сброс: удалить и контейнеры, и тома с данными
```

После `docker compose down -v` стенд при следующем `up -d` будет как новый: без ваших дашбордов,
правил алертинга, data view в Kibana и накопленных логов и метрик. Образы при этом остаются на диске;
удалить и их: `docker compose down -v --rmi all`.

## Если что-то не работает

Общие команды: `docker compose ps` (состояние), `docker compose logs <сервис> --tail 50` (логи
контейнера), `docker compose restart <сервис>` (перезапуск).

**Порт занят.** Ошибка вида `Bind for 127.0.0.1:23000 failed: port is already allocated` или
`address already in use`. Найдите, кто занял порт: macOS/Linux — `lsof -iTCP:23000 -sTCP:LISTEN`,
Windows — `netstat -ano | findstr :23000`. Остановите ту программу или поменяйте левую часть порта
в `compose.yaml` (например, `"127.0.0.1:23001:3000"`) и открывайте новый адрес.

**Elasticsearch завершается или перезапускается** (`Exited`/`Restarting` в `docker compose ps`,
Kibana и Filebeat не стартуют). Смотрите `docker compose logs elasticsearch --tail 50`:
- код выхода 137, `OutOfMemoryError` или просто «тихая» смерть — Docker не хватает памяти.
  Дайте ему не меньше 4 ГБ (см. «Требования») и закройте лишние программы;
- Linux: `max virtual memory areas vm.max_map_count [65530] is too low` — выполните
  `sudo sysctl -w vm.max_map_count=262144` (чтобы сохранить после перезагрузки, добавьте строку
  `vm.max_map_count=262144` в `/etc/sysctl.conf`). Для Docker Desktop на Windows (WSL 2):
  `wsl -d docker-desktop sysctl -w vm.max_map_count=262144`;
- Mac с чипом M4, в логе `SIGILL`: известная проблема Java в Docker (замечена на macOS 15.2) —
  обновите macOS или в `compose.yaml` у `elasticsearch` замените строку `ES_JAVA_OPTS` на
  `ES_JAVA_OPTS: "-Xms512m -Xmx512m -XX:UseSVE=0"` и добавьте рядом `CLI_JAVA_OPTS: "-XX:UseSVE=0"`.

После исправления: `docker compose up -d`.

**Kibana пишет «Kibana server is not ready yet».** Это нормально первые 1–2 минуты после запуска.
Подождите, пока `docker compose ps` покажет у `kibana` `(healthy)`, и обновите страницу. Если не
дождались — проверьте, что `elasticsearch` в состоянии `(healthy)`, и посмотрите `docker compose logs kibana --tail 50`.

**В Discover пусто.**
- Проверьте интервал времени справа вверху: например, «Last 15 minutes».
- Data view должен иметь шаблон индексов `filebeat-*` и поле времени `@timestamp`.
- Проверьте, что логи вообще доходят: `curl -s "http://127.0.0.1:29200/filebeat-*/_count"`. Если `0` или
  ошибка — подождите полминуты после запуска, проверьте `docker compose ps filebeat` и
  `docker compose logs filebeat --tail 50`.
- Если пользуетесь Colima и ноутбук «спал», часы виртуальной машины могут отстать: сравните
  `docker run --rm python:3.12.16-slim date -u` с реальным временем UTC; помогает `colima restart`.

**Панель Grafana показывает «No data».**
- В панели выбран источник данных Prometheus.
- Запрос без опечаток: выполните его в Prometheus (http://localhost:29090, вкладка Query) — если пусто
  и там, ошибка в самом запросе (имя метрики, фигурные скобки, кавычки).
- Интервал времени панели — последние минуты (например, «Last 15 minutes»), а не прошлый период.
- Нагрузка идёт: `docker compose ps loadgen` в состоянии `Up` (если нет — `docker compose start loadgen`).

**Алерт не доходит до пейджера.**
- В правиле выбран контакт-пойнт `seminar-webhook` (блок настройки уведомлений в правиле), а не `grafana-default-email`.
- Посмотрите состояние правила в Grafana (Alerting → Alert rules): Normal, Pending или Firing.
  Помните про интервал вычисления группы и pending period — уведомление приходит не мгновенно.
- Откройте пейджер http://localhost:28090 (страница обновляется сама каждые 5 секунд).
- Посмотрите логи: `docker compose logs grafana pager --tail 100` — ошибки отправки вебхука видны в логах Grafana,
  а каждое полученное уведомление — строкой в логах `pager`.
