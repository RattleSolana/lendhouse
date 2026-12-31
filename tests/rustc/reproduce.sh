#!/bin/bash
# Builds the Solana programs again, and fails unless each is the one in its rustc/program.sha256, byte for byte:
#
#   tests/rustc/reproduce.sh [OUT]
#
# It takes the committed source at HEAD, or at $REV, and builds it with the pinned platform tools in a container
# that has a pinned system and no network. It needs git, docker, and `tools/setup.sh solana`. $IMAGE can name
# another system with bash and python3, to see that it makes no difference.
set -euo pipefail
cd "$(dirname "$0")"
image=${IMAGE:-python@sha256:8ecf205d1da0963036b80808e1d91b2a92c6eb305ecf9e663b5b4934e33d0f1f}
tools=$(realpath "${PLATFORM_TOOLS:-${LENDHOUSE_TOOLCHAINS:-$HOME/.cache/lendhouse}/platform-tools}")
revision=$(git rev-parse --verify "${REV:-HEAD}^{commit}")
out=$(realpath -m "${1:-$(mktemp -d)}")
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
mkdir -p "$out" "$work/source"
git -C ../.. archive "$revision" kernel solana programs tests/rustc tools | tar -x -C "$work/source"
echo "Building $revision in $image"
docker run --rm --network none --user "$(id -u):$(id -g)" -e PLATFORM_TOOLS=/tools -e PYTHONDONTWRITEBYTECODE=1 \
  -v "$tools:/tools:ro" -v "$work/source:/source:ro" -v "$out:/out" "$image" \
  bash -c 'for name in $(python3 /source/tools/programs.py); do /source/tests/rustc/build.sh $name /out/$name.so >/dev/null || exit 1; done'
cat "$work"/source/programs/*/rustc/program.sha256 | (cd "$out" && sha256sum --check)
echo "The same programs, in $out"
