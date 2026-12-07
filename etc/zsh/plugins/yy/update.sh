#!/usr/bin/env bash
set -e

source "$ENV/lib/bash/fs.sh"

DIR=$(main-script-directory)
create-temp-directory TEMP_DIR
cd "${TEMP_DIR:?}"

codex completion zsh >_codex
copy-if-diff _codex "$DIR"
echo
