#!/usr/bin/env bash
# Build only from pre-verified local media. Never copy weights into an image layer.
set -euo pipefail
umask 077
[[ $# == 2 ]] || { echo "Usage: $0 MEDIA NEW_OUTPUT" >&2; exit 2; }
media=$(realpath -e "$1")
out=$(realpath -m "$2")
: "${MINERU_BASE:?Preload an openEuler Python 3.12 base}"
image=${MINERU_IMAGE:-ictpaw-mineru:4.5.6-cpu}
cd "$(dirname "$(realpath "$0")")/../.."
sha256sum --strict --quiet -c SHA256SUMS
[[ ! -e "$out" && "$out" != "$PWD"/* ]]
docker image inspect "$MINERU_BASE" >/dev/null
if docker image inspect "$image" >/dev/null 2>&1; then
    echo "Use a new MINERU_IMAGE tag" >&2; exit 2
fi
(
    cd "$media"
    test -z "$(find wheels models -type l -print -quit)"
    sha256sum --strict --quiet -c MEDIA.sha256
    find wheels models -type f -print0 | LC_ALL=C sort -z | xargs -0 sha256sum | cmp - MEDIA.sha256
)
stage=$(mktemp -d)
trap 'rm -rf -- "$stage"' EXIT
mkdir "$stage/wheels"
cp "$media"/wheels/*.whl "$stage/wheels/"
cp deploy/mineru/Dockerfile evolution/documents/worker.py "$stage/"
cp deploy/mineru/requirements-linux-py312.txt "$stage/requirements.txt"
DOCKER_BUILDKIT=1 docker build --network=none --pull=false --build-arg "BASE_IMAGE=$MINERU_BASE" -t "$image" "$stage"
docker run --rm --pull=never --read-only --network none --cap-drop ALL \
    --tmpfs /tmp:mode=1777 --mount "type=bind,src=$media/models,dst=/models,readonly" \
    --entrypoint /opt/mineru/venv/bin/mineru-kit "$image" models verify --tier standard
mkdir "$out"
cp -a "$media/models" "$out/"
cp deploy/mineru/compose.yaml "$out/"
docker image save -o "$out/worker.tar" "$image"
printf 'MINERU_IMAGE=%s\n' "$image" >"$out/release.env"
docker image inspect --format '{{.Id}}' "$image" >"$out/image.id"
(cd "$out"; find worker.tar models compose.yaml image.id release.env -type f -print0 | LC_ALL=C sort -z | xargs -0 sha256sum >SHA256SUMS)
