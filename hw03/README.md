# 03. Веб-сервис в Kubernetes

Сервис на Go развёрнут в локальном кластере kind. В штатном состоянии у Deployment `web` три готовые реплики. При попытке обновления на отсутствующий образ Kubernetes сохранил старые поды. После `kubectl rollout undo` Deployment снова указывает на `hw03-web:v1`.

## Как устроен стенд

- [Кластер kind](kind.yaml) состоит из одного узла. Три реплики позволяют проверить доступность сервиса во время обновления. Отказ узла на этом стенде не проверяется.
- [Namespace](k8s/namespace.yaml) изолирует ресурсы работы. [Service](k8s/service.yaml) типа ClusterIP выбирает поды с меткой `app: web` и направляет запросы с порта 80 на именованный порт `http` (8080).
- [Deployment](k8s/deployment.yaml) запускает три экземпляра [приложения](main.go) от непривилегированного пользователя. На контейнер запрошено 100m CPU и 64 MiB памяти, лимиты составляют 500m и 128 MiB. При обновлении разрешён один дополнительный под (`maxSurge: 1`), недоступных реплик быть не должно (`maxUnavailable: 0`).
- [ConfigMap](k8s/configmap.yaml) задаёт приветствие. [Kustomize](k8s/kustomization.yaml) создаёт Secret `web-auth` из случайного токена. Приложение читает оба файла из томов при каждом запросе, которому они нужны. Значение токена в YAML и образ не входит.

| GET | Поведение |
| --- | --- |
| `/` | Возвращает приветствие из файла `/etc/web/message`. |
| `/pod` | Сверяет Bearer-токен с `/run/secrets/web/token`. При совпадении отдаёт имя пода, иначе возвращает 401. |
| `/livez` | Отвечает 200, если HTTP-сервер работает. Kubelet проверяет его каждые 10 секунд. |
| `/readyz` | Отвечает 200, если оба файла доступны и непусты, иначе 503. Проверка выполняется каждые 3 секунды. |

## Запуск с нуля

Нужны локальный Docker с BuildKit, kind, kubectl со встроенным Kustomize, Go 1.24 или новее, OpenSSL и curl. Выполняйте команды из `hw03` в одном отдельном окне Bash или Zsh. Для первой сборки нужен доступ к базовым образам из [Dockerfile](Dockerfile) и образу узла kind.

### 1. Создать отдельный кластер и загрузить образ

В отдельном окне задайте путь к kubeconfig и функцию для команд kubectl. Если кластер уже работает, после этого блока перейдите к разделу «Проверки до обновления».

```sh
export KUBECONFIG="$HOME/.local/share/psad-hw03/config"
kube3() {
  kubectl --kubeconfig "$KUBECONFIG" --context kind-psad-hw03 -n hw03 "$@"
}
```

Создавайте кластер только при свободном имени `psad-hw03` и свободном пути к kubeconfig.

```sh
kind get clusters
mkdir -p -m 700 "$(dirname "$KUBECONFIG")"
kind create cluster --name psad-hw03 --config kind.yaml --kubeconfig "$KUBECONFIG"
kube3 get nodes

go test -count=1 -cover ./... && go vet ./...
docker build -t hw03-web:v1 .
kind load docker-image hw03-web:v1 --name psad-hw03
docker exec psad-hw03-control-plane crictl images | grep hw03-web
```

### 2. Применить YAML и создать Secret

Скопируйте манифесты из `k8s/` во временный каталог и сгенерируйте в нём токен для Secret. Оставьте каталог до конца проверки доступа.

```sh
umask 077
work=$(mktemp -d) &&
  cp k8s/*.yaml "$work/" &&
  openssl rand -hex 32 > "$work/token" &&
  kube3 apply --server-side -k "$work"
kube3 rollout status deployment/web --timeout=90s
kube3 get namespace hw03
```

## Проверки до обновления

Если вы открыли новое окно для уже работающего стенда, восстановите временный файл из Secret. При запуске с нуля пропустите этот блок. Перенаправление вывода обязательно.

```sh
umask 077
work=$(mktemp -d) &&
  kube3 get secret web-auth -o go-template='{{index .data "token" | base64decode}}' > "$work/token"
```

Проверьте образ, реплики, привязку Service, ресурсы и пробы.

```sh
kube3 get deployment web -o wide
kube3 get pods -l app=web
kube3 get service web
kube3 get endpointslices -l kubernetes.io/service-name=web
kube3 exec deployment/web -- wget -qO- http://web
kube3 describe deployment web | sed -n '/Limits:/,/SecretName:/p'
```

Команда с `wget` обращается к Service по DNS-имени из пода. Для локальных HTTP-запросов откройте туннель на свободном порту 18083. Он ведёт к одному из подов, выбранных по Service. Число доступных адресов проверяется отдельно по EndpointSlice.

```sh
base=http://127.0.0.1:18083
kubectl --context kind-psad-hw03 -n hw03 port-forward --address 127.0.0.1 \
  svc/web 18083:80 >"$work/pf.log" 2>&1 &
pf=$!
```

Проверьте журнал туннеля первой командой. Когда появится строка `Forwarding from`, выполните остальные команды. Последний запрос передаёт заголовок авторизации через стандартный ввод, чтобы токен не попал в вывод терминала и аргументы процесса.

```sh
cat "$work/pf.log"
kube3 get cm web-config -o jsonpath='{.data.message}{"\n"}'
kube3 get secret web-auth
curl -fsS -w 'HTTP %{http_code}\n' "$base/"
curl -fsS -w 'HTTP %{http_code}\n' "$base/livez"
curl -fsS -w 'HTTP %{http_code}\n' "$base/readyz"
curl -sS -w 'HTTP %{http_code}\n' "$base/pod"
sed 's/^/Authorization: Bearer /' "$work/token" |
  curl -q -fsS -H @- -w 'HTTP %{http_code}\n' "$base/pod"
```

### Обновление ConfigMap

В этом запуске обновление тома заняло около минуты. После правки повторяйте `curl`, пока сервис не ответит `ConfigMap updated`.

```sh
kube3 patch cm web-config --type merge -p '{"data":{"message":"ConfigMap updated"}}'
curl -fsS "$base/"
```

Верните исходное значение и дождитесь ответа `Hello from kind!`. Проверьте имена подов и столбец RESTARTS.

```sh
kube3 patch cm web-config --type merge -p '{"data":{"message":"Hello from kind!"}}'
curl -fsS "$base/"
kube3 get pods -l app=web
```

## Неудачное обновление и откат

Образ `hw03-web:missing` на узле отсутствует. Политика `imagePullPolicy: Never` разрешает только локальные образы. Обе команды `rollout status` до отката должны завершиться ошибкой. Выполняйте их интерактивно без `set -e`, чтобы перейти к диагностике и откату.

```sh
kube3 get deployment web -o wide
kube3 set image deployment/web web=hw03-web:missing
kube3 rollout status deployment/web --timeout=10s

kube3 get pods -l app=web
kube3 get deployment web -o wide
kube3 exec deployment/web -- wget -qO- http://web
kube3 get events --field-selector reason=ErrImageNeverPull
kube3 get rs -l app=web
kube3 get endpointslices -l kubernetes.io/service-name=web
kube3 rollout status deployment/web --timeout=90s
kube3 get endpointslices -o jsonpath='{range .items[*].endpoints[*]}{.targetRef.name}{"  ready="}{.conditions.ready}{"\n"}{end}'
```

Первые 10 секунд ограничивают ожидание клиента kubectl. Затем контроллер Deployment фиксирует отсутствие прогресса за 60 секунд (`progressDeadlineSeconds`). Проверьте причину в Conditions и выполните откат вручную.

```sh
kube3 describe deployment web | sed -n '/Conditions:/,/Events:/p'
kube3 rollout undo deployment/web
kube3 rollout status deployment/web --timeout=90s
kube3 get deployment web -o wide
kube3 get pods -l app=web
kube3 get rs -l app=web
kube3 exec deployment/web -- wget -qO- http://web
curl -fsS -w 'HTTP %{http_code}\n' "$base/"
```

## Результаты локального запуска

Проверено на macOS arm64 с Docker 29.6.2, kind v0.33.0, Kubernetes v1.37.0, kubectl v1.36.2 и Go 1.27.0. Номера страниц относятся к [фотоотчёту](hw03-report.pdf).

| Этап | Наблюдение | Страницы |
| --- | --- | --- |
| Сборка и запуск | [Тесты](main_test.go) и `go vet` прошли. Префикс ID образа `b8245c1bf83d` совпал в Docker и на узле kind. Namespace `hw03` получил статус Active. | 1–3 |
| До обновления | Образ `hw03-web:v1`, READY 3/3, три адреса в EndpointSlice. На `/`, `/livez` и `/readyz` получен HTTP 200. | 4–6 |
| Настройки и доступ | На `/pod` без токена получен 401, с токеном 200 и имя пода. Текст ответа изменился вслед за ConfigMap и вернулся к исходному без перезапуска подов. | 7–8 |
| Неверный тег | Новый под `web-6cb6897c97-vdngt` получил `ErrImageNeverPull` и `ready=false`. Все три пода с версией `v1` сохранили статус `Ready`. Контрольный запрос через Service вернул `Hello from kind!`. Deployment зафиксировал `ProgressDeadlineExceeded`. | 9–10 |
| После отката | Снова `hw03-web:v1`, READY 3/3, UP-TO-DATE 3, AVAILABLE 3. У неудачной ReplicaSet ноль подов. Повторный запрос вернул `Hello from kind!` и HTTP 200. | 11 |

Тесты с детектором гонок (`go test -race ./...`) прошли успешно. В режиме `dry-run` API-сервер Kubernetes принял конфигурацию всех пяти объектов.

В отчёте показаны отдельные контрольные запросы. Непрерывную доступность под нагрузкой и работу на нескольких узлах не проверял. Имена подов, адреса и идентификатор пересобранного образа могут отличаться.

## Завершение работы

Остановите только созданный выше туннель и удалите временные файлы текущего запуска. Кластер останется доступен.

```sh
kill "$pf"
wait "$pf" 2>/dev/null || true
rm -f "${work:?}/token" "$work/pf.log"
find "${work:?}" -maxdepth 1 -name '*.yaml' -type f -delete
rmdir "${work:?}"
```

Когда стенд больше не нужен, удалить только этот кластер можно командой `kind delete cluster --name psad-hw03 --kubeconfig "$KUBECONFIG"`.

## Примеры семинара

В основе работы лежат [ClusterIP и селектор Service](https://github.com/Vvil1568/ProductionServerAppDeployment/blob/aabfe1dabefa296015bee14f0413da8da6295f02/3.%20Основы%20Кубернетес/firstserv/service.yaml), [параметры RollingUpdate](https://github.com/Vvil1568/ProductionServerAppDeployment/blob/aabfe1dabefa296015bee14f0413da8da6295f02/3.%20Основы%20Кубернетес/rollouttest/deployment.yaml) и [настройки проверок и ресурсов](https://github.com/Vvil1568/ProductionServerAppDeployment/blob/aabfe1dabefa296015bee14f0413da8da6295f02/3.%20Основы%20Кубернетес/liveness/deployment.yaml). Для задания число реплик увеличено с двух до трёх, а приложение использует отдельные пути для liveness и readiness.
