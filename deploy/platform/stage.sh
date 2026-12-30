#!/usr/bin/env bash
# Install a trusted release in a fresh permanent directory. Do not relocate virtualenvs.
set -euo pipefail
umask 027
[[ $# == 2 ]] || { echo "Usage: $0 VERIFIED_MEDIA NEW_ABSOLUTE_PREFIX" >&2; exit 2; }
media=$(realpath -e "$1")
prefix=$2
[[ "$prefix" = /* && ! -e "$prefix" && ! -L "$prefix" ]] || exit 2
cd "$(dirname "$(realpath "$0")")/../.."
sha256sum --strict --quiet -c SHA256SUMS
(
    cd "$media"
    sha256sum --strict --quiet -c MEDIA.sha256
    sha256sum arsi.tar.gz node uv wheels/*.whl | LC_ALL=C sort | cmp - <(LC_ALL=C sort MEDIA.sha256)
)
mkdir -p "$prefix/source"
{ echo SHA256SUMS; cut -c 67- SHA256SUMS; } | tar -cf - -T - | tar -xf - -C "$prefix/source"
cd "$prefix/source"
sha256sum --strict --quiet -c SHA256SUMS
export PATH="$media:$PATH" UV_OFFLINE=1 PIP_NO_INDEX=1 UV_PYTHON_DOWNLOADS=never
export HUB_VENV="$prefix/venv" WHEELHOUSE="$media/wheels"
if [[ ${WITH_EVALUATOR:-0} == 1 ]]; then
    mkdir "$prefix/arsi"
    tar -xzf "$media/arsi.tar.gz" -C "$prefix/arsi"
    install -m 0755 "$media/node" "$prefix/node"
    export BRIDGE_SLOTS="$prefix/slots" NODE_BIN="$prefix/node" ARSI_HOME="$prefix/arsi"
    export ARSI_COMMIT=772674874ca0dd1976f421563f2d2155f118719b ICTPAW_SDK_ONLY=1
    bash deploy/install-offline.sh
else
    uv venv --offline --no-python-downloads --python "${PYTHON311:-/usr/bin/python3.11}" "$HUB_VENV"
    uv pip install --python "$HUB_VENV/bin/python" --offline --no-index --only-binary :all: \
        --link-mode=copy --find-links "$WHEELHOUSE" -r evolution/locks/q2.txt
    uv pip check --python "$HUB_VENV/bin/python" --offline
fi
"$HUB_VENV/bin/python" -B -m unittest extensions.tests.test_platform extensions.tests.test_personal extensions.tests.test_python_sop extensions.tests.test_python_box
chgrp -R "${PLATFORM_GROUP:-ictpaw-platform}" "$prefix"
chmod -R g+rX,go-w "$prefix"
