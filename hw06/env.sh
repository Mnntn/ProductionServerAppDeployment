# shellcheck shell=bash
# Выполнить из hw06 перед работой со стендом.
export KUBECONFIG="$PWD/.local/kubeconfig"
export HELM_CACHE_HOME="$PWD/.local/helm/cache"
export HELM_CONFIG_HOME="$PWD/.local/helm/config"
export HELM_DATA_HOME="$PWD/.local/helm/data"
mkdir -p "$PWD/.local" && chmod 700 "$PWD/.local"
