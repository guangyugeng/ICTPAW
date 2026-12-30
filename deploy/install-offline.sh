#!/usr/bin/env bash
# Run from a versioned, read-only checkout, with trusted media already mounted.
set -euo pipefail
cd "$(dirname "$(realpath "$0")")/.."
: "${WHEELHOUSE:?Path to the local wheel directory}"
: "${ARSI_HOME:?Path to a built ARSI distribution}"
: "${ARSI_COMMIT:?Full commit of that distribution}"
: "${NODE_BIN:?Absolute path to an independent Node runtime}"
: "${BRIDGE_SLOTS:?Path for immutable version directories}"
: "${HUB_VENV:?New Hub venv path}"
PYTHON311=${PYTHON311:-/usr/bin/python3.11}
export UV_OFFLINE=1 UV_PYTHON_DOWNLOADS=never PIP_NO_INDEX=1
export QWENPAW_TELEMETRY_DISABLED=true PYTHONDONTWRITEBYTECODE=1
test -f "$ARSI_HOME/dist/src/index.js"
test -d "$ARSI_HOME/node_modules"
test -x "$NODE_BIN"
test -d "$WHEELHOUSE"
test -x "$PYTHON311"
if test -e "$HUB_VENV"; then echo "Choose a new Hub venv path. Existing environment kept." >&2; exit 1; fi
for id in q2 s2 j2 e2 a1; do
  if test -e "$BRIDGE_SLOTS/$id"; then echo "Existing slot $id. Use the upgrade procedure." >&2; exit 1; fi
done
uv venv --offline --no-python-downloads --python "$PYTHON311" "$HUB_VENV"
py="$HUB_VENV/bin/python"
uv pip install --offline --no-python-downloads --python "$py" --no-index --only-binary :all: \
  --link-mode=copy --find-links "$WHEELHOUSE" -r evolution/locks/q2.txt
uv pip check --offline --python "$py"
"$PYTHON311" -I -B deploy/check-hub-python.py "$HUB_VENV" --relink "$PYTHON311"
if [[ ${ICTPAW_SDK_ONLY:-0} != 1 ]]; then
  "$py" -I -B deploy/guard-self-call.py --install
  "$py" -I -B deploy/guard-self-call.py --check
  "$py" -I -B deploy/guard-self-call.py --viewer --install
  "$py" -I -B deploy/guard-self-call.py --viewer --check
fi
"$py" -m evolution.slots --python "$PYTHON311" --wheels "$WHEELHOUSE" q2 s2 j2 e2
"$py" -m evolution.registry a1 --source "$ARSI_HOME" --revision "$ARSI_COMMIT" --node "$NODE_BIN"
EVO_SLOTS=q2,s2,j2,e2,a1 "$py" -B -m evolution.partners
EVO_SLOTS=q2,s2,j2,e2,a1 "$py" -u -m evolution.flow
