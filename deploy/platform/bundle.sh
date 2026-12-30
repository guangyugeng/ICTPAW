#!/usr/bin/env bash
# Usage: bash deploy/platform/bundle.sh MEDIA NEW_OUTPUT RELEASE
set -euo pipefail
umask 077
[[ $# == 3 ]] || { echo "Usage: $0 MEDIA NEW_OUTPUT RELEASE" >&2; exit 2; }
media=$(realpath -e "$1")
out=$(realpath -m "$2")
tag=$3
: "${BASE_IMAGE:?Specify a preloaded openEuler base image with Python 3.11}"
[[ $tag =~ ^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,99}$ && $tag != latest ]] || exit 2
cd "$(dirname "$(realpath "$0")")/../.."
[[ "$out" != "$PWD"/* ]] || exit 2
test -z "$(git status --porcelain --untracked-files=no)"
commit=$(git rev-parse --verify HEAD)
platform=ictpaw-extensions:$tag
hub=ictpaw-stock-hub:$tag
runtime=ictpaw-stock-runtime:$tag
base_id=$(docker image inspect --format '{{.Id}}' "$BASE_IMAGE")
test "$(docker image inspect --format '{{.Os}}/{{.Architecture}}' "$BASE_IMAGE")" = linux/amd64
for image in "$runtime" "$hub" "$platform"; do
    if docker image inspect "$image" >/dev/null 2>&1; then
        echo "Refusing to reuse local image tag $image" >&2
        exit 1
    fi
done
stage=$(mktemp -d)
trap 'rm -rf -- "$stage"' EXIT
mkdir "$stage/source"
git archive "$commit" | tar -x -C "$stage/source"
(cd "$stage/source" && sha256sum --quiet -c SHA256SUMS)
# Keep unrelated experiments and any local files out of the build context.
mkdir "$stage/context" "$stage/context/source" "$stage/context/wheels"
(
    cd "$stage/source"
    { echo SHA256SUMS; cut -c 67- SHA256SUMS; } | tar -cf - -T - | tar -xf - -C "$stage/context/source"
)
cd "$stage/context"
install -m 0755 "$media/node" "$media/uv" .
cp "$media/arsi.tar.gz" .
cp "$media"/wheels/*.whl wheels/
cp "$media/MEDIA.sha256" .
sha256sum --strict --quiet -c MEDIA.sha256
# Reject unlisted wheels as well as missing or modified files.
sha256sum arsi.tar.gz node uv wheels/*.whl | LC_ALL=C sort > actual
LC_ALL=C sort MEDIA.sha256 | cmp - actual
mkdir "$out"
export DOCKER_BUILDKIT=1
for target in stock-runtime stock-hub extensions; do
    docker build --pull=false --network=none --target "$target" \
        --build-arg "BASE_IMAGE=$BASE_IMAGE" --label "org.opencontainers.image.revision=$commit" \
        -f source/deploy/platform/Dockerfile -t "ictpaw-$target:$tag" .
done
# All validation uses disposable data, no access to live runtimes or the Docker socket.
docker run --rm --pull=never --network none --read-only --tmpfs /tmp:mode=1777 \
    --tmpfs /var/lib/ictpaw-platform:uid=10001,gid=10001,mode=0700 \
    "$platform" python -B -m unittest extensions.tests.test_platform extensions.tests.test_personal extensions.tests.test_python_sop extensions.tests.test_python_box
docker run --rm --pull=never --network none --read-only --tmpfs /tmp:mode=1777 \
    --tmpfs /var/lib/ictpaw-platform:uid=10001,gid=10001,mode=0700 \
    "$platform" python -B -m extensions.tests.smoke > "$out/acceptance.txt"
for image in "$hub" "$runtime"; do
    docker run --rm --pull=never --network none --env HOME=/tmp --entrypoint /opt/ictpaw/hub/bin/python \
        "$image" -c 'from importlib.util import find_spec; assert find_spec("qwenpaw.hub") and not find_spec("qwenpaw.sop_center")'
done
docker image save -o "$out/images.tar" "$hub" "$runtime" "$platform"
for image in "$hub" "$runtime" "$platform"; do
    image_id=$(docker image inspect --format '{{.Id}}' "$image")
    printf '%s %s\n' "$image" "$image_id"
done > "$out/images.ids"
printf 'HUB_IMAGE=%s\nRUNTIME_IMAGE=%s\nPLATFORM_IMAGE=%s\n' "$hub" "$runtime" "$platform" > "$out/release.env"
printf 'revision=%s\nbase=%s\nbase_id=%s\n' "$commit" "$BASE_IMAGE" "$base_id" > "$out/build.txt"
cp source/deploy/platform/{compose.yaml,README.md} source/deploy/docker/{managed.yaml,seed.py} MEDIA.sha256 "$out/"
tar -cf "$out/source.tar" -C source .
cd "$out"
sha256sum acceptance.txt build.txt compose.yaml images.ids images.tar managed.yaml \
    MEDIA.sha256 README.md release.env seed.py source.tar > DELIVERY.sha256
echo "Ready: $out"
