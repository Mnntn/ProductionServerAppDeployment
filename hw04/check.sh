#!/usr/bin/env bash
# Проверка с машины, на которой запущен kind.
set -euo pipefail
CDPATH='' cd "$(dirname "$0")"
cert=.local/tls.crt
base=https://localhost:18443
issuer="$base/realms/master"
admin_api="$base/admin/realms/master"

https() {
  curl -q --silent --show-error --max-time 15 --noproxy '*' --cacert "$cert" "$@"
}

openssl s_client -connect 127.0.0.1:18443 -servername localhost -CAfile "$cert" \
  -verify_hostname localhost -verify_return_error -brief </dev/null

https --fail "$issuer/.well-known/openid-configuration" | jq -e --arg expected "$issuer" '
  {issuer, authorization_endpoint, token_endpoint}
  | if .issuer == $expected and
       .authorization_endpoint == ($expected + "/protocol/openid-connect/auth") and
       .token_endpoint == ($expected + "/protocol/openid-connect/token")
    then . else error("Не совпадают внешние адреса OIDC") end'

code=$(https -o /dev/null -w '%{http_code}' "$admin_api")
echo "GET /admin/realms/master без токена — HTTP $code"
[[ $code == 401 ]]

code=$(
  ./lab.sh kubectl get secret keycloak-admin -o jsonpath='{.data.password}' \
    | openssl base64 -A -d \
    | https --fail -d 'client_id=admin-cli&username=admin&grant_type=password' \
        --data-urlencode password@- "$issuer/protocol/openid-connect/token" \
    | jq -er '.access_token | select(type == "string" and length > 0) | "Authorization: Bearer " + .' \
    | https -H @- -o /dev/null -w '%{http_code}' "$admin_api"
)
echo "GET /admin/realms/master с токеном  — HTTP $code"
[[ $code == 200 ]]
