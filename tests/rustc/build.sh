#!/bin/bash
# Builds a program for Solana with Rust's compiler, from its proved Rattle source: tests/rustc/build.sh PROGRAM OUT.so
# These aren't the programs to ship, which solana/prove.sh makes. They show that another compiler reads the source alike.
#
# PROGRAM is a file of programs/*/rustc without its ending. If it has the name of its folder in programs, it is made of the crates
# that `crates` beside it lists, each after what it uses: the folder, the name, and the crates that it uses. Any other file
# there is a program for tests, and uses none.
set -euo pipefail
repo=$(cd "$(dirname "$0")/../.." && pwd)
name=$1
out=$(realpath -m "$2")
rustc=${PLATFORM_TOOLS:-${LENDHOUSE_TOOLCHAINS:-$HOME/.cache/lendhouse}/platform-tools}/rust/bin/rustc
main=("$repo"/programs/*/rustc/"$name.rs")
[ -e "${main[0]}" ] && [ ${#main[@]} = 1 ] || { echo "no program $name, or more than one" >&2; exit 2; }
folder=$(dirname "${main[0]}")
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
cp -r "$repo/tests/rustc/src" "$work/src"
cp "${main[0]}" "$work/src"
cd "$work"
flags=(--edition 2021 --target sbpf-solana-solana -C opt-level=3 -C panic=abort -C codegen-units=1
  -C overflow-checks=on --remap-path-prefix "$work=." -L "$work")
using=()
if [ "$folder" = "$repo/programs/$name/rustc" ]; then
  while read -r source crate below; do
    python3 "$repo/tools/to_rust.py" "$repo/$source/src" "$work/$crate"
    # shellcheck disable=SC2086
    "$rustc" "${flags[@]}" -C embed-bitcode=yes --crate-type rlib --crate-name "$crate" "$work/$crate/lib.rs" \
      -o "$work/lib$crate.rlib" $([ -z "$below" ] || printf -- "--extern %s " $below)
    using+=(--extern "$crate")
  done <"$folder/crates"
fi
# The linker only warns when a function needs more stack than Solana gives it.
"$rustc" "${flags[@]}" -C lto=fat --crate-type cdylib --crate-name lendhouse "${using[@]}" \
  "src/$name.rs" -o "$work/lendhouse.so" 2>&1 | tee "$work/log" >&2
if grep -q "^Error" "$work/log"; then exit 1; fi
"${PLATFORM_TOOLS:-${LENDHOUSE_TOOLCHAINS:-$HOME/.cache/lendhouse}/platform-tools}"/llvm/bin/llvm-objcopy --strip-all "$work/lendhouse.so" "$out"
sha256sum "$out"
