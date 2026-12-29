#!/usr/bin/env bash
# Optional, online review only. Never run during deployment or Hub startup.
set -euo pipefail
dest=${1:?Usage: bash evolution/clone-references.sh /new/path [--verify-only]}
mode=${2:-clone}
case "$mode" in
    clone) mkdir -p "$(dirname "$dest")"; mkdir "$dest" ;;
    --verify-only) test -d "$dest" ;;
    *) exit 2 ;;
esac
here=$(cd "$(dirname "$0")" && pwd)
checkout() {
    local upstream=$1 sha=$2 subpath=$3 tree="$dest/${1##*/}"
    if [[ "$mode" == clone ]]; then
        git init -q "$tree"
        git -C "$tree" remote add origin "https://github.com/$upstream.git"
        git -C "$tree" fetch --depth=1 --no-tags origin "$sha"
        if [[ -n "$subpath" ]]; then
            git -C "$tree" sparse-checkout set --cone "$subpath"
        fi
        git -C "$tree" checkout -q --detach FETCH_HEAD
    fi
    test "$(git -C "$tree" rev-parse HEAD)" = "$sha"
    test -z "$(git -C "$tree" status --porcelain --untracked-files=no)"
    printf '%s  %s\n' "$sha" "$upstream"
}
checkout agentscope-ai/QwenPaw 6528d6f3dd961c2e4090871b9ae4bfb514c8087d ''
checkout agentscope-ai/QwenPaw-Data dcba4a476d6504cbd7b1d17cf2d710f582322442 ''
checkout langfuse/langfuse 9d347aed3230124dd441834a7041e1871384b025 web/src/features/annotation-queues
checkout OpenHands/SkillRefiner 5d595de4eca6451cece5251327cf23fb8c1de5be ''
src="$dest/QwenPaw-Data/packages/qwenpaw-data-tracing"
cmp "$src/src/qwenpaw_data/tracing/core/score.py" "$here/qdata/score.py"
cmp "$src/LICENSE" "$here/qdata/LICENSE"
cmp "$src/NOTICE" "$here/qdata/NOTICE"
test -f "$dest/langfuse/web/src/features/annotation-queues/README.md"
test -f "$dest/QwenPaw/tests/e2e/test_hub_local_runtime.py"
