# 04. Keycloak в Kubernetes через Helm

По заданию был написан Helm-чарт и развернут Keycloak 26.8.2 в production. Keycloak сам принимает HTTPS с самоподписанным сертификатом. Пользователи, настройки и данные realm хранятся в PostgreSQL 17.12.

Helm показывает `deployed`, оба Pod готовы. OpenSSL подтвердил подпись сертификата и имя сервера. Вход в консоль прошёл успешно. На запрос настроек realm `master` административный API ответил `401` без токена и `200` с токеном.

## 1. Создание стенда и установка

Все команды выполняются из каталога `hw04`. На macOS использовал локальный Docker Desktop, kind 0.33.0, Kubernetes 1.37.0, kubectl 1.36.2, Helm 4.2.2, Bash, OpenSSL 3.6, curl и jq. Нужен свободный TCP-порт 18443. Если релиз уже установлен, можно сразу [перейти к проверкам](#2-проверка-релиза-и-режима-запуска).

В [kind.yaml](kind.yaml) описан один узел. Docker привязывает порты приложения и API Kubernetes только к loopback. Для кластера используется отдельный файл `.local/kubeconfig`. Скрипт [lab.sh](lab.sh) проверяет адрес API и передаёт kubectl и Helm путь к этому файлу, контекст `kind-psad-hw04` и namespace `hw04`. Текущий контекст пользователя сохраняется. Каталог `.local/` исключён из Git через [.gitignore](.gitignore).

```bash
mkdir -p -m 700 .local
kind create cluster --name psad-hw04 --config kind.yaml \
  --kubeconfig .local/kubeconfig --wait 120s
./lab.sh kubectl get nodes

docker pull quay.io/keycloak/keycloak:26.8.2
docker pull postgres:17.12-alpine
kind load docker-image --name psad-hw04 quay.io/keycloak/keycloak:26.8.2
kind load docker-image --name psad-hw04 postgres:17.12-alpine
```

Команда `prepare` создаёт namespace и три Secret, затем сохраняет открытый сертификат в `.local/tls.crt`. Скрипт генерирует случайные пароли и закрытый ключ во временном подкаталоге `.local/` и удаляет этот подкаталог при выходе. При повторном запуске он использует существующие Secret, поэтому пароль уже созданной базы остаётся прежним.

```bash
./lab.sh prepare
./lab.sh helm lint ./keycloak
./lab.sh helm template keycloak ./keycloak
./lab.sh helm install keycloak ./keycloak --wait --timeout 7m
```

[Chart.yaml](keycloak/Chart.yaml) задаёт версию чарта и тег Keycloak. В [values.yaml](keycloak/values.yaml) вынесены образы, внешний URL, NodePort, имя администратора, имена Secret и размер тома. В шаблоны и историю Helm попадают только ссылки на Secret.

## 2. Проверка релиза и режима запуска

```bash
./lab.sh kubectl config current-context
./lab.sh helm list --time-format 2006-01-02
./lab.sh helm get manifest keycloak | grep -E '^kind:|^  name:'
./lab.sh helm get hooks keycloak
```

В namespace `hw04` установлен релиз `keycloak` ревизии 1 из чарта `keycloak-0.1.0`. В основном манифесте пять объектов. Шаблон тестового Pod Helm хранит отдельно как хук.

![Контекст kind, проверка чарта, статус deployed и состав установленного релиза](screenshots/helm.png)

```bash
./lab.sh kubectl get deploy,sts,pod,svc
./lab.sh kubectl get rs,controllerrevision,cm,secret,endpointslice
./lab.sh kubectl logs deploy/keycloak -c keycloak | grep -oE 'Listening on: .*|Profile prod .*'
```

В [шаблоне Keycloak](keycloak/templates/keycloak.yaml) аргумент `start` запускает сервер в режиме production. Журнал подтверждает это строкой `Profile prod activated`. У Deployment и StatefulSet готова одна реплика из одной. Оба контейнера работают без перезапусков.

![Готовность Keycloak и PostgreSQL, порты сервисов и профиль prod в журнале](screenshots/resources.png)

### Как запрос попадает в Keycloak

Docker передаёт трафик с порта **18443** на порт **30443** узла kind. У Service `keycloak` это NodePort. Внутри кластера у того же Service порт **443**. Оба пути ведут на именованный порт `https` контейнера **8443**, где Keycloak завершает TLS.

`KC_HTTP_ENABLED=false` отключает обычный HTTP. В `KC_HOSTNAME` задан полный внешний URL со схемой и портом, чтобы ссылки для входа и адрес издателя токенов совпадали с адресом браузера. Порт управления **9000** доступен внутри кластера. В Service он не включён.

### Какие ресурсы появились

| Объект | Назначение |
| --- | --- |
| Deployment `keycloak` | Управляет Pod через ReplicaSet. Стратегия `Recreate` останавливает старую реплику перед обновлением. Init-контейнер ждёт ответа PostgreSQL через `pg_isready`. |
| Service `keycloak` | По меткам релиза и приложения выбирает Pod Keycloak. Kubernetes обновляет адреса готовых Pod в EndpointSlice. |
| StatefulSet `keycloak-db` | Даёт Pod базы постоянное имя `keycloak-db-0` и повторно подключает его том. ControllerRevision хранит версии шаблона Pod. |
| Service `keycloak-db` | Headless-сервис с `clusterIP: None`. Параметр `KC_DB=postgres` выбирает драйвер, а `KC_DB_URL` указывает на DNS-имя сервиса, порт 5432 и базу `keycloak`. Порт БД доступен только внутри кластера. |
| ConfigMap `keycloak-initdb` | При первом запуске PostgreSQL выполняет SQL из ConfigMap. Скрипт создаёт роль `keycloak` без прав суперпользователя и передаёт ей владение одноимённой базой. Схему таблиц создаёт сам Keycloak. |
| PVC `data-keycloak-db-0` и PV | StatefulSet запрашивает 1 GiB с режимом `ReadWriteOnce`. В kind класс `standard` выделяет локальный том. PostgreSQL хранит данные в подкаталоге `pgdata` на этом томе. |
| Secret `keycloak-db` и `keycloak-admin` | Первый хранит разные пароли для суперпользователя PostgreSQL и прикладной роли. Второй задаёт пароль начального администратора через `KC_BOOTSTRAP_ADMIN_PASSWORD`. |
| Secret `keycloak-tls` | Сертификат и ключ смонтированы только для чтения. `KC_HTTPS_CERTIFICATE_FILE` и `KC_HTTPS_CERTIFICATE_KEY_FILE` указывают на эти файлы. |
| Secret `sh.helm.release.v1.keycloak.v1` | Helm сохраняет в нём состояние первой ревизии релиза. |
| Pod `keycloak-test-realm` | По команде `helm test` выполняет запрос к таблице `realm` от имени прикладной роли. После успеха Helm удаляет Pod. |

Kubernetes также создаёт в namespace служебный аккаунт `default` и ConfigMap `kube-root-ca.crt` с сертификатом центра сертификации кластера. Приложениям не нужен доступ к API Kubernetes, поэтому автоматическое монтирование токена отключено. Группа `fsGroup: 1000` позволяет процессу Keycloak читать файлы TLS с правами `0440`.

Для размещения Pod планировщик учитывает запросы CPU и памяти. Keycloak запрашивает 250m CPU и 512 MiB, PostgreSQL — 100m и 128 MiB. Лимиты памяти составляют 1536 и 512 MiB соответственно.

Параметры `KC_HEALTH_ENABLED` и `KC_METRICS_ENABLED` включают диагностику и метрики, в том числе проверку соединения с БД. Kubernetes опрашивает по HTTPS три пути на порту управления. Проба `/health/started` даёт до пяти минут на запуск, `/health/ready` определяет готовность принимать запросы, `/health/live` служит для обнаружения зависания.

## 3. Сертификат и HTTPS

```bash
docker port psad-hw04-control-plane
cert=.local/tls.crt
openssl x509 -in "$cert" -noout -subject -issuer -dates -ext subjectAltName
openssl verify -CAfile "$cert" -check_ss_sig -verify_hostname localhost < "$cert"
```

Сертификат выпущен на 90 дней с ключом RSA 3072 бит. В SAN указаны имя и IP-адрес. Издатель совпадает с владельцем, а `-check_ss_sig` проверяет собственную подпись сертификата. OpenSSL вернул `OK`.

![Публикация портов только на loopback, поля сертификата и проверка его подписи](screenshots/certificate.png)

```bash
./lab.sh kubectl get secret keycloak-tls
./check.sh
```

[check.sh](check.sh) проверяет сертификат работающего сервера с помощью `openssl s_client` и передаёт curl доверенный файл через `--cacert`. Системное хранилище доверия остаётся без изменений. При соединении согласован TLS 1.3, OpenSSL подтвердил имя сервера. Для контроля без файла доверия curl вернул код 60, а с заведомо неверным именем OpenSSL сообщил `hostname mismatch`.

Затем скрипт получает документ OpenID Connect и сверяет `issuer`, `authorization_endpoint` и `token_endpoint` с ожидаемыми внешними адресами. Запрос к Admin API без токена вернул `401`. После получения токена через клиент `admin-cli` тот же запрос вернул `200`. Пароль и токен передаются через стандартный ввод и не выводятся в терминал.

![TLS 1.3, проверенное имя сервера, внешние адреса OpenID Connect и ответы Admin API](screenshots/tls.png)

## 4. Вход в консоль

В браузере я открыл консоль и вошёл под именем `admin`. Если браузер предупреждает о самоподписанном сертификате, перед входом нужно сверить отпечаток SHA-256 с отпечатком локального файла. Последняя команда копирует пароль в буфер обмена macOS без вывода на экран.

```bash
openssl x509 -in .local/tls.crt -noout -fingerprint -sha256
open 'https://localhost:18443/admin/'
./lab.sh kubectl get secret keycloak-admin -o jsonpath='{.data.password}' | openssl base64 -A -d | pbcopy
```

![Форма входа Keycloak до ввода учётных данных](screenshots/login.png)

После входа на вкладке **Server info** видны realm `master`, пользователь `admin` и версия 26.8.2.

![Консоль администратора после входа и версия Keycloak на вкладке Server info](screenshots/console.png)

## 5. Проверка хранения данных

Чтобы проверить сохранность данных, я перезапустил StatefulSet из [шаблона PostgreSQL](keycloak/templates/postgres.yaml). Этот шаг на короткое время прерывает доступ к БД. Для обычной проверки работающего стенда достаточно выполнить последние две команды.

```bash
./lab.sh kubectl rollout restart statefulset/keycloak-db
./lab.sh kubectl rollout status statefulset/keycloak-db --timeout=120s
./lab.sh kubectl get pvc -o custom-columns=CLAIM:.metadata.name,STATUS:.status.phase,SIZE:.status.capacity.storage
./lab.sh kubectl logs keycloak-db-0 | grep 'Skipping initialization'
./lab.sh helm test keycloak --logs
./check.sh
```

У нового Pod изменился UID, а имя подключённого PV и идентификатор администратора в таблице `user_entity` сохранились. PostgreSQL нашёл существующую базу и пропустил инициализацию. [Тест Helm](keycloak/templates/tests/realm.yaml) нашёл активный realm `master` и завершился со статусом `Succeeded`.

![Том в состоянии Bound, повторное подключение базы и успешный SQL-тест Helm](screenshots/database.png)

Сразу после замены Pod первая попытка получить токен вернула HTTP `500`. В журнале Keycloak была ошибка закрытого соединения с PostgreSQL. Через несколько секунд повторная проверка прошла без перезапуска Keycloak. У базы одна реплика, поэтому стенд допускает перерыв при её перезапуске. Том переживает замену Pod, но при удалении кластера kind данные теряются.
