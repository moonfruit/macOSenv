#!/usr/bin/env bash

set -e

compose=(docker compose -f "$(dirname "$0")/compose.yaml")
cache_dir=${XDG_CACHE_HOME:-"$HOME/.cache"}/env/seq
stamp=$cache_dir/last-update
interval=$((7 * 24 * 60 * 60))

if [[ -f $stamp ]]; then
    last_update=$(date -r "$stamp" +%s)
    if (($(date +%s) - last_update < interval)); then
        printf '%s\n' '[+] check 1/1' ' ✔ Image datalust/seq  Skipped (checked within the last 7 days)' ''
        exit 0
    fi
fi

running=$("${compose[@]}" ps --status running -q app)
if [[ -z $running ]]; then
    printf '%s\n' '[+] check 1/1' ' ✔ Container seq-app-1  Skipped (not running)' ''
    exit 0
fi

mkdir -p "$cache_dir"
"${compose[@]}" up -d --pull always app
echo
touch "$stamp"
