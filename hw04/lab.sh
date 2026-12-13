#!/usr/bin/env bash
# Все команды относятся только к кластеру, созданному для этой работы.
set -euo pipefail
umask 077
lab="$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)/.local"
export KUBECONFIG="$lab/kubeconfig"
export HELM_CACHE_HOME="$lab/cache/helm" HELM_CONFIG_HOME="$lab/config/helm" HELM_DATA_HOME="$lab/data/helm"
context=kind-psad-hw04
namespace=hw04

kubectl_hw04() {
  kubectl --kubeconfig "$KUBECONFIG" --context "$context" --cache-dir "$lab/cache/kubectl" \
    --namespace "$namespace" "$@"
}

server=$(kubectl_hw04 config view --minify -o jsonpath='{.clusters[0].cluster.server}')
if [[ ! $server =~ ^https://127\.0\.0\.1:[0-9]+$ ]]; then
  echo "Ожидается локальный API kind в $KUBECONFIG" >&2
  exit 1
fi

case ${1:-} in
  kubectl)
    shift
    kubectl_hw04 "$@"
    ;;
  helm)
    shift
    helm --kubeconfig "$KUBECONFIG" --kube-context "$context" --namespace "$namespace" "$@"
    ;;
  prepare)
    if [[ -z $(kubectl_hw04 get namespace "$namespace" --ignore-not-found -o name) ]]; then
      kubectl_hw04 create namespace "$namespace"
    fi
    tmp=$(mktemp -d "$lab/prepare.XXXXXX")
    trap 'rm -rf "$tmp"' EXIT

    # Повторный запуск сохраняет пароли уже инициализированной БД и сертификат.
    if [[ -z $(kubectl_hw04 get secret keycloak-db --ignore-not-found -o name) ]]; then
      openssl rand -hex 32 | tr -d '\n' > "$tmp/postgres-password"
      openssl rand -hex 32 | tr -d '\n' > "$tmp/db-password"
      kubectl_hw04 create secret generic keycloak-db \
        --from-file=postgres-password="$tmp/postgres-password" --from-file=password="$tmp/db-password"
    fi
    if [[ -z $(kubectl_hw04 get secret keycloak-admin --ignore-not-found -o name) ]]; then
      openssl rand -hex 24 | tr -d '\n' > "$tmp/admin-password"
      kubectl_hw04 create secret generic keycloak-admin --from-file=password="$tmp/admin-password"
    fi
    if [[ -z $(kubectl_hw04 get secret keycloak-tls --ignore-not-found -o name) ]]; then
      openssl req -x509 -newkey rsa:3072 -nodes -sha256 -days 90 -subj '/CN=localhost' \
        -addext 'subjectAltName=DNS:localhost,IP:127.0.0.1' \
        -addext 'basicConstraints=critical,CA:FALSE' -addext 'extendedKeyUsage=serverAuth' \
        -keyout "$tmp/tls.key" -out "$tmp/tls.crt"
      kubectl_hw04 create secret tls keycloak-tls --cert="$tmp/tls.crt" --key="$tmp/tls.key"
    fi
    kubectl_hw04 get secret keycloak-tls -o jsonpath='{.data.tls\.crt}' \
      | openssl base64 -d -A > "$lab/tls.crt"
    openssl x509 -in "$lab/tls.crt" -noout -subject -dates -ext subjectAltName
    ;;
  *)
    echo "Использование: $0 prepare | helm ... | kubectl ..." >&2
    exit 2
    ;;
esac
