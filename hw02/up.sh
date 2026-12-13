#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
umask 077

# Пароли нужны и после пересоздания контейнеров с теми же томами.
if [[ ! -e .env ]]; then
  for key in HW02_DB_PASSWORD HW02_ADMIN_PASSWORD HW02_NPM_PASSWORD; do
    password=$(openssl rand -hex 24)
    printf '%s=%s\n' "$key" "$password"
  done > .env
fi

mkdir -p .local
if [[ ! -s .local/ca.crt ]]; then
  openssl genrsa -out .local/ca.key 2048
  openssl req -x509 -new -key .local/ca.key -days 3650 -sha256 \
    -subj '/CN=HW02 Local CA' -addext 'basicConstraints=critical,CA:TRUE' \
    -addext 'keyUsage=critical,keyCertSign,cRLSign' -out .local/ca.crt
fi
if [[ ! -s .local/server.key ]] || ! openssl verify \
    -CAfile .local/ca.crt -verify_hostname keycloak.localhost \
    -purpose sslserver .local/server.crt >/dev/null 2>&1; then
  openssl genrsa -out .local/server.key 2048
  openssl req -new -key .local/server.key -subj '/CN=keycloak.localhost' -out .local/server.csr
  openssl x509 -req -in .local/server.csr -days 365 -sha256 \
    -CA .local/ca.crt -CAkey .local/ca.key -CAcreateserial \
    -out .local/server.crt -extfile /dev/stdin <<'EXT'
basicConstraints=critical,CA:FALSE
subjectAltName=DNS:keycloak.localhost
extendedKeyUsage=serverAuth
keyUsage=critical,digitalSignature,keyEncipherment
EXT
fi

docker compose up -d --wait --wait-timeout 180

# Вход в NPM. Пароль и токен передаются через stdin, без аргументов процесса.
api=http://127.0.0.1:8181/api
token=$(sed -n 's/^HW02_NPM_PASSWORD=//p' .env |
  jq -Rc '{identity:"admin@hw02.test", secret:.}' |
  curl -q --noproxy '*' -fsS --json @- "$api/tokens" | jq -er .token)

npm_api() {
  local path=$1
  shift
  printf 'Authorization: Bearer %s\n' "$token" |
    curl -q --noproxy '*' -fsS -H @- "$api/nginx/$path" "$@"
}

# Повторный запуск обновляет те же записи в NPM.
cert=$(npm_api certificates | jq -r '.[] | select(.nice_name == "hw02-localhost") | .id')
if [[ -z "$cert" ]]; then
  cert=$(npm_api certificates --json '{"provider":"other","nice_name":"hw02-localhost"}' | jq -er .id)
fi
npm_api "certificates/$cert/upload" -F certificate=@.local/server.crt \
  -F certificate_key=@.local/server.key >/dev/null

host=$(npm_api proxy-hosts | jq -r '.[] | select(.domain_names == ["keycloak.localhost"]) | .id')
config=$(jq -n --argjson cert "$cert" '{
  domain_names: ["keycloak.localhost"], certificate_id: $cert, ssl_forced: true,
  forward_scheme: "http", forward_host: "keycloak", forward_port: 8080,
  advanced_config: ([
    "more_clear_input_headers Forwarded X-Forwarded-*;",
    "more_set_input_headers \"X-Forwarded-Host: keycloak.localhost\" \"X-Forwarded-Port: 8443\";",
    "proxy_buffer_size 16k;",
    "proxy_buffers 8 16k;"
  ] | join("\n"))
}')
if [[ -z "$host" ]]; then
  npm_api proxy-hosts --json "$config" >/dev/null
else
  npm_api "proxy-hosts/$host" -X PUT --json "$config" >/dev/null
fi

# NPM применяет конфигурацию асинхронно.
realm=https://keycloak.localhost:8443/realms/master
if ! curl -q --noproxy '*' -fs --retry 8 --retry-delay 1 --retry-all-errors \
    --resolve keycloak.localhost:8443:127.0.0.1 --cacert .local/ca.crt \
    "$realm/.well-known/openid-configuration" |
    jq -er --arg realm "$realm" '.issuer | select(. == $realm)'; then
  echo "Не удалось подтвердить адрес Keycloak через NPM. Проверьте docker compose ps и docker compose logs npm." >&2
  exit 1
fi
