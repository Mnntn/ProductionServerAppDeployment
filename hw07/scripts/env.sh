#!/usr/bin/env bash
# Общие параметры локального стенда.
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
CLUSTER=psad-hw07
export CONTEXT=kind-$CLUSTER
export KIND_EXPERIMENTAL_PROVIDER=docker
export KUBECONFIG="$ROOT/.local/kubeconfig"
export GOCACHE="$ROOT/.local/go-cache" GOMODCACHE="$ROOT/.local/go-mod" GOTOOLCHAIN=local
export TMPDIR="$ROOT/.local/tmp" XDG_CACHE_HOME="$ROOT/.local/cache" PYTHONDONTWRITEBYTECODE=1
mkdir -p "$TMPDIR" "$XDG_CACHE_HOME" "$GOCACHE" "$GOMODCACHE" "$ROOT/.local/kube-cache"
chmod 700 "$ROOT/.local"
