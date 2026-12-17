#!/usr/bin/env bash
set -euo pipefail
source "$ENV/lib/bash/color.sh"
source "$ENV/lib/bash/native.sh"

h1 "Updating uv tools"
if run-if-exists uv --version; then
    uv tool upgrade --all
    uv cache prune
fi
echo
