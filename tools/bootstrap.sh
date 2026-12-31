#!/bin/bash
# Bootstraps the Rattle compiler in .toolchain, and goes on from where an earlier run stopped.
#
#   tools/bootstrap.sh          run it again until it says that stages 4 and 5 are equal
#
# Rattle's own bootstrap.sh starts by deleting its stages, though stage 1, which takes hours, can
# resume from its work folder. This runs the same script without that line, and skips the later
# stages that have finished.
set -euo pipefail
self=$(realpath "$0")
cd "$(dirname "$0")/../.toolchain/rattle"
script=$(sed '/^rm -rf build\/stage/d; s|^cd "$(dirname "$0")"$|:|' bootstrap.sh)
[ "$(diff <(cat bootstrap.sh) <(echo "$script") | grep -c '^<')" = 2 ] || {
  echo "error: Rattle's bootstrap.sh isn't the one that this was written for" >&2; exit 1; }
if [ -x build/stage1/bootstrap ]; then
  script=$(sed 's|^  compile_with_antt build/stage1/bootstrap$|  echo "Stage 1 is there already"|' <<<"$script")
fi
antt=$PWD/build/cargo/release/antt
# The last step of stage 1 deletes what it has when it starts over, though it takes over an hour. Once it
# has counted the pieces of the executable, only those are missing, and they depend on nothing but what
# is in the folder. So this runs what is left of the two scripts, by their own text.
if [ ! -x build/stage1/bootstrap ] && grep -qxE '[0-9]+' build/stage1/bootstrap.work/Count 2>/dev/null; then
  echo "Stage 1: the rest of its $(cat build/stage1/bootstrap.work/Count) pieces"
  assemble=$PWD/bootstrap/assemble.sh stage0=$PWD/reference/stage0/stage0.sh
  made=$(sed -n '/^piece() {$/,$p' "$assemble") check=$(sed -n '/assemble\.sh" made$/,$p' "$stage0" | tail -n +2)
  [ "$(grep -c '^mv ' <<<"$made")" = 1 ] && [ "$(tail -1 <<<"$check")" = 'mv made "$output"' ] || {
    echo "error: these aren't the scripts that this was written for" >&2; exit 1; }
  fit=$(awk '/^MemAvailable/ { print ($2 < 4.3e6 ? 1 : int($2 / 4.3e6)) }' /proc/meminfo)
  common="set -euo pipefail; shopt -s inherit_errexit"
  (
    export ANTT=$antt ANTT_CACHE_DIR=$PWD/build/stage1/antt-cache
    export JOBS=${JOBS:-$((fit < $(nproc) ? fit : $(nproc)))}
    export SKIPPED=$PWD/bootstrap/skipped UNCOMPILED=$PWD/bootstrap/uncompiled
    at=$PWD modules=$PWD/bootstrap/modules.sh target=$PWD/build/stage1/bootstrap
    cd build/stage1/bootstrap.work
    rm -f *.out errors
    imports=$at/bootstrap/imports bash -c "$common; source \"\$1\"; output=made; $made" assemble.sh "$modules"
    imports=$at/reference/stage0/imports bash -c "$common; source \"\$1\"; output=\$2; $check" stage0.sh "$modules" "$target"
  )
  exec "$self"
fi
# A module is cached only by a run that had the memory to elaborate it. Stage 1 starts with 4 GiB for
# each job, which is too little for the larger crates, so that each batch of them would fail and
# start over. This does each crate once, alone, with nearly all of the memory.
# The cache holds only for the build of antt that filled it, and Rattle's script uses its own.
seen=build/stage1/bootstrap.work/src
if [ ! -x build/stage1/bootstrap ] && [ -x "$antt" ] && compgen -G "$seen/Seen_*.antt" >/dev/null; then
  for module in $(ls -tr "$seen"/Seen_*.antt); do
    echo "cache: $(basename "$module" .antt)"
    (cd "$seen/.." && ANTT_CACHE_DIR=${ANTT_CACHE_DIR:-$PWD/../antt-cache} "$antt" check --step-limit 400000000000 \
      --memory-limit 256GiB --process-memory "${CRATE_MEMORY:-11GiB}" "src/$(basename "$module")" >/dev/null) || true
  done
fi
exec bash -c "$script" bootstrap.sh
