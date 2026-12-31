#!/bin/bash
# Recreates the toolchain on a fresh x86-64 Linux machine.
#
#   setup.sh antt      Rattle's sources at the pinned revision, and AnTT built from them (about 20 minutes, 9 GiB)
#   setup.sh rattle    the Rattle compiler, by its own bootstrap (its README asks for 12 cores and 32 GiB). Run it again if it stops
#   setup.sh bazel     Bazel, which builds and proves the crates
#   setup.sh solana    the Agave release and the platform tools that build sBPF
#
# Everything goes to $LENDHOUSE_TOOLCHAINS (default: ~/.cache/lendhouse), which is outside of the repository.
# .toolchain, which git ignores, is a link to Rattle's checkout. antt-project.json files use it.
# It needs git, curl, gcc, bzip2, python3 with pip and the package cryptography, and rustup.
set -euo pipefail

RATTLE_REV=3237c1496bb7566637d2bacf51c67d8c984d4e56
AGAVE=v4.5.2
AGAVE_SHA=57705a1dc97306cdf5c43026c0b4baaa99c3b4601fc07c40dd42abc0f38a3933
PLATFORM_TOOLS=v1.52
PLATFORM_TOOLS_SHA=8b3861e93daf085ec12b65c4fac374d9bec4587a3de16871da6b08ab0c1d907e
BAZEL=9.3.1
BAZEL_SHA=7f775b54bbec487efaf0f49ccda1d2ed02cd34f582edfdd6aeeec76e39ef585c

here=$(cd "$(dirname "$0")" && pwd)
root=${LENDHOUSE_TOOLCHAINS:-$HOME/.cache/lendhouse}
mkdir -p "$root"

check() { # check SHA FILE
  echo "$1  $2" | sha256sum --check --quiet
}

sources() {
  if [ ! -d "$root/rattle/.git" ]; then
    git init -q "$root/rattle"
    git -C "$root/rattle" remote add origin https://github.com/anthropics/rattle
  fi
  if [ "$(git -C "$root/rattle" rev-parse -q --verify HEAD || true)" != "$RATTLE_REV" ]; then
    git -C "$root/rattle" fetch -q --depth 1 origin "$RATTLE_REV"
    git -C "$root/rattle" checkout -q "$RATTLE_REV"
  fi
  ln -sfn "$root/rattle" "$here/../.toolchain"
}

antt() {
  sources
  (cd "$root/rattle/antt" && cargo build --release -p antt -p antt-core)
}

rattle() {
  sources
  (cd "$root/rattle/antt" && rustup target add x86_64-unknown-linux-musl)
  "$here/bootstrap.sh"
}

bazel() {
  curl -sSfL -o "$root/bazel" \
    "https://github.com/bazelbuild/bazel/releases/download/$BAZEL/bazel-$BAZEL-linux-x86_64"
  check "$BAZEL_SHA" "$root/bazel"
  chmod +x "$root/bazel"
}

solana() {
  curl -sSfL -o "$root/agave.tar.bz2" \
    "https://github.com/anza-xyz/agave/releases/download/$AGAVE/solana-release-x86_64-unknown-linux-gnu.tar.bz2"
  check "$AGAVE_SHA" "$root/agave.tar.bz2"
  tar -xjf "$root/agave.tar.bz2" -C "$root" && rm "$root/agave.tar.bz2"
  mkdir -p "$root/platform-tools"
  curl -sSfL -o "$root/platform-tools.tar.bz2" \
    "https://github.com/anza-xyz/platform-tools/releases/download/$PLATFORM_TOOLS/platform-tools-linux-x86_64.tar.bz2"
  check "$PLATFORM_TOOLS_SHA" "$root/platform-tools.tar.bz2"
  tar -xjf "$root/platform-tools.tar.bz2" -C "$root/platform-tools" && rm "$root/platform-tools.tar.bz2"
}

[ $# -gt 0 ] || { sed -n '2,12s/^# \{0,1\}//p' "$0"; exit 2; }
# Whoever keeps more programs in a copy of this repository may need more tools for them.
more=
[ ! -e "$here/setup-more.sh" ] || source "$here/setup-more.sh"
for part; do
  case $part in
    antt|rattle|bazel|solana) "$part" ;;
    *) [[ " $more " != *" $part "* ]] || { "$part"; continue; }
      echo "error: no part named $part" >&2; exit 2 ;;
  esac
done
