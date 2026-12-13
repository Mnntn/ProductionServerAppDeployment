# Домашнее задание № 2. Keycloak за NGINX Proxy Manager

По [заданию на слайде 24](https://github.com/Vvil1568/ProductionServerAppDeployment/blob/aabfe1dabefa296015bee14f0413da8da6295f02/2.%20Докер-композиции%20и%20сеть/presentation.pptx) Keycloak запущен в режиме production. HTTPS обслуживает NGINX Proxy Manager (NPM).

## Как устроен стенд

В [compose.yaml](compose.yaml) три сервиса. Как в [примере demo_cert](https://github.com/Vvil1568/ProductionServerAppDeployment/tree/aabfe1dabefa296015bee14f0413da8da6295f02/2.%20Докер-композиции%20и%20сеть/demo_cert), прокси и приложение подключены к общей сети. Для базы данных выделена отдельная сеть.

1. **NGINX Proxy Manager** принимает HTTPS на [keycloak.localhost:8443](https://keycloak.localhost:8443/) и передаёт запросы по HTTP на `keycloak:8080` внутри Docker. На хосте опубликованы только два порта NPM на `127.0.0.1` — `8443` для Keycloak и `8181` для панели NPM.
2. **Keycloak** запускается командой `start` из образа `quay.io/keycloak/keycloak:24.0`. Поскольку TLS завершается на прокси, включён `KC_HTTP_ENABLED`. NPM заменяет входящие заголовки `X-Forwarded-*`, а Keycloak учитывает их благодаря `KC_PROXY_HEADERS=xforwarded`. Параметр `KC_HOSTNAME_URL` задаёт внешний адрес, а `KC_HOSTNAME_STRICT_BACKCHANNEL=true` сохраняет его и для серверных запросов OpenID Connect.
3. **PostgreSQL** хранит данные Keycloak. Сервис Keycloak ждёт готовности базы по `pg_isready`. Данные PostgreSQL, настройки и сертификаты NPM сохраняются в именованных томах.

## Запуск

Команды выполняются из `hw02`. Нужны Docker Compose с поддержкой `--wait`, Bash, OpenSSL 3, curl 7.82 или новее, jq и Python 3.

```bash
./up.sh
docker compose ps --format 'table {{.Name}}\t{{.Image}}\t{{.Status}}'
docker compose logs keycloak | grep 'Profile prod activated'
docker compose exec -T npm nginx -t
```

При первом запуске [up.sh](up.sh) генерирует случайные пароли и создаёт локальный центр сертификации с самоподписанным корневым сертификатом. По схеме со слайдов 22–23 ключом центра подписывается серверный сертификат с `SAN=DNS:keycloak.localhost`. Скрипт запускает Compose, загружает в NPM серверный сертификат и его ключ через API и создаёт Proxy Host. Закрытый ключ центра остаётся на хосте.

| Сервис | Логин | Переменная пароля в локальном `.env` |
| --- | --- | --- |
| [Консоль Keycloak](https://keycloak.localhost:8443/admin/master/console/) | `admin` | `HW02_ADMIN_PASSWORD` |
| [Панель NPM](http://127.0.0.1:8181/) | `admin@hw02.test` | `HW02_NPM_PASSWORD` |

Файл `.env` и каталог `.local/` исключены из Git через [.gitignore](.gitignore). Для остановки с сохранением данных выполните `docker compose down`, для повторного запуска — `./up.sh`. Сохраните `.env` вместе с томами.

## Проверка и результаты

### Состояние контейнеров и прокси

При первом тесте с пустыми томами NPM не успел запуститься из-за загрузки списка IP-адресов AWS. Для локального стенда эта загрузка отключена через `IP_RANGES_FETCH_ENABLED=false`. После этого запуск прошёл и с пустыми томами, и после пересоздания контейнеров с сохранёнными данными. В журнале Keycloak 24.0.5 появилась строка `Profile prod activated`. Конфигурация nginx прошла проверку.

![Вывод docker compose ps для трёх контейнеров](screenshots/compose-ps.png)

*Keycloak, NGINX Proxy Manager и PostgreSQL прошли проверки готовности (`healthy`).*

![Proxy Host в панели NGINX Proxy Manager](screenshots/npm-proxy-host.png)

*NPM направляет запросы для `keycloak.localhost` на `http://keycloak:8080`. Статус прокси — `Online`.*

### HTTPS и сертификат

```bash
openssl s_client -connect 127.0.0.1:8443 -servername keycloak.localhost \
  -verify_hostname keycloak.localhost -verify_return_error -CAfile .local/ca.crt -brief </dev/null

curl --noproxy '*' --resolve keycloak.localhost:8443:127.0.0.1 \
  --cacert .local/ca.crt -fsSL -o /dev/null -w '%{http_code} %{url_effective}\n' \
  https://keycloak.localhost:8443/
```

OpenSSL подтвердил цепочку доверия через `.local/ca.crt` и имя `keycloak.localhost`. При проверке имени `localhost` получена ошибка `hostname mismatch`. После перенаправлений curl получил `200 https://keycloak.localhost:8443/admin/master/console/`.

Для проверки в отдельном сеансе Chrome for Testing разрешено исключение только для отпечатка открытого ключа сервера (SPKI). Системное хранилище доверия, `hosts` и пользовательские профили не менялись. В обычном браузере возможно предупреждение о неизвестном центре сертификации.

![Сведения о защищённом подключении и сертификате в Chrome](screenshots/https-certificate.png)

*Сертификат для `keycloak.localhost` выдал `HW02 Local CA`. Отпечаток SHA-256 совпал с отпечатком локального сертификата.*

### Вход в Keycloak

После входа через [главную страницу стенда](https://keycloak.localhost:8443/) браузер открыл консоль администратора. В адресной строке сохранились HTTPS, имя хоста и порт `8443`.

![Административная консоль Keycloak после входа по HTTPS](screenshots/keycloak-admin.png)

*Пользователь `admin` вошёл в консоль управления realm `master`.*

```bash
python3 check.py
```

Скрипт [check.py](check.py) проверил `issuer` (`https://keycloak.localhost:8443/realms/master`), отправил форму входа и обменял код авторизации на токен с PKCE. Запрос к `/admin/realms/master` без токена вернул `401`, с токеном — `200`. После проверки скрипт завершил сеанс.
