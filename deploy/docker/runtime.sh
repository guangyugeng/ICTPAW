#!/usr/bin/env bash
set -euo pipefail
umask 077
: "${QWENPAW_RUNTIME_ID:?Launch this image through Hub}"
: "${QWENPAW_RUNTIME_INTERNAL_TOKEN:?Missing Hub runtime credentials}"
: "${QWENPAW_WORKING_DIR:?Missing managed workspace}"
if [[ ! -f "$QWENPAW_WORKING_DIR/config.json" ]]; then
    qwenpaw init --defaults --accept-security
fi
exec qwenpaw app --host 0.0.0.0 --port 8088
