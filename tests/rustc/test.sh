#!/bin/bash
# Builds the programs for Solana with Rust's compiler, and tests the exact binaries as each program's test.sh does.
#
#   tests/rustc/test.sh [OUT]     needs `tools/setup.sh solana` first, and Rust with crates.io
#
# OUT is a new folder for the programs and, in a folder for each, the results of its tests.
set -euo pipefail
cd "$(dirname "$0")/../.."
root=${LENDHOUSE_TOOLCHAINS:-$HOME/.cache/lendhouse}
out=$(realpath -m "${1:-$(mktemp -d)/results}")
mkdir "$out"
export PLATFORM_TOOLS=$root/platform-tools
programs=$(python3 tools/programs.py)
for program in $programs; do tests/rustc/build.sh "$program" "$out/$program.so"; done
for program in $programs; do programs/"$program"/test.sh "$out" "$out/$program"; done
echo "All programs from Rust's compiler passed their tests. Results: $out"
