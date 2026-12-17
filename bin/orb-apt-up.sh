#!/usr/bin/env bash
set -euo pipefail

if [[ -z "${PROXY_ENABLED:-}" ]] && command -v proxy &>/dev/null; then
	exec proxy "$0" "$@"
fi

orb sudo apt update && orb sudo apt upgrade --autoremove --yes
