#!/usr/bin/env bash
# Build the job image using only the preloaded base and a verified local wheelhouse.
set -euo pipefail
umask 027
[[ $# == 2 && -n "${BASE_IMAGE:-}" ]] || { echo 'Set BASE_IMAGE and supply MEDIA and a new IMAGE_TAG' >&2; exit 2; }
media=$(realpath -e "$1")
tag=$2
cd "$(dirname "$(realpath "$0")")/../.."
sha256sum --strict --quiet -c SHA256SUMS
docker image inspect "$BASE_IMAGE" --format '{{.Id}}'
if docker image inspect "$tag" >/dev/null 2>&1; then
    echo 'Choose a new image tag' >&2
    exit 1
fi
stage=$(mktemp -d)
trap 'rm -rf -- "$stage"' EXIT
cp deploy/python/{Dockerfile,requirements.txt,worker.py} "$stage/"
mkdir "$stage/wheels"
install -m 0755 "$media/uv" "$stage/uv"
cp "$media"/wheels/*.whl "$stage/wheels/"
cd "$stage"
sha256sum uv wheels/*.whl | LC_ALL=C sort | cmp - <(LC_ALL=C sort "$media/PYTHON.sha256")
DOCKER_BUILDKIT=1 docker build --pull=false --network=none --build-arg BASE_IMAGE="$BASE_IMAGE" -t "$tag" .
docker image inspect "$tag" --format '{{.Id}} {{.Config.User}}'
