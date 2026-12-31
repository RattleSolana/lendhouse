#!/bin/bash
# Runs every check: the proofs of the model, the kernel and the programs of programs/list, the kernel's Rust crate, the
# programs' proofs down to their bytes, their tests in LiteSVM and on local validators, and the same programs built by Rust's
# compiler. QUICK=1 leaves out the broken copies, which take most of the time, and the second kernel for the programs' files.
# With a new folder as WORK its results stay there, and `tests/broken.sh WORK` can do those afterwards.
# docs/integration-status.md has the last full run.
#
#   ./check.sh [OUT]   needs `tools/setup.sh antt rattle bazel solana` first
#
# OUT is a new folder for the results of the tests and the programs. Commit changes of the sources first:
# tests/broken.sh breaks them and puts them back.
set -euo pipefail
cd "$(dirname "$0")"
python3 -c 'import cryptography' || { echo "The tests need Python's package cryptography" >&2; exit 2; }
[ -z "${WORK:-}" ] || mkdir -p "$WORK"
work=$(realpath "${WORK:-$(mktemp -d)}")
[ -n "${WORK:-}" ] || trap 'rm -rf "$work"' EXIT
out=$(realpath -m "${1:-$work/out}")
echo "== Commit $(git rev-parse HEAD), $(git status --porcelain | wc -l) changed files, $(date -u +%FT%TZ)"
echo "== The kernel is alone, and each layer uses only those below it"
programs=$(python3 tools/programs.py)
python3 tools/layers.py
python3 tools/links.py
python3 tests/rustc/mutations.py --there
python3 tools/proof_mutations.py --there
[ ! -e tests/more.sh ] || tests/more.sh there
tests/model.sh
solana/check.sh

echo "== The code of the kernel and of the programs keeps its contracts"
tools/bazel.sh build //kernel //solana/accounts //solana/onchain $(printf "//programs/%s " $programs)

echo "== The kernel as a Rust crate, against the reference ledger"
python3 tools/to_rust.py --check kernel/src rust/src
printf '%s\n' 1 2 3 4 | xargs -P4 -I{} sh -c 'python3 tests/crate_steps.py --steps "$1" --seed "$2" >"$3-$2"' - "${CRATE_STEPS:-50000}" {} "$work/steps"
for seed in 1 2 3 4; do
  LEDGER_STEPS=$work/steps-$seed CARGO_TARGET_DIR=$work/crate cargo test --quiet --locked --manifest-path rust/Cargo.toml | grep "^test result: .* [1-9][0-9]* passed"
done

echo "== The programs for Solana that are proved down to their bytes, and their tests"
# Both of AnTT's kernels judge each file, but for a QUICK run, where only the faster one does.
kernel=$([ -n "${QUICK:-}" ] && echo new || echo both)
for program in stamp $programs; do KERNEL=$kernel solana/prove.sh "$program" "$work/$program"; done
cat solana/stamp/program.sha256 $(printf "programs/%s/solana/program.sha256 " $programs) | (cd "$work" && sha256sum -c) | tee "$work/hashes"
[ "$(wc -l <"$work/hashes")" = $(($(wc -w <<<"$programs") + 1)) ] || { echo "a program has no hash" >&2; exit 1; }
solana/stamp/test.py "${LENDHOUSE_TOOLCHAINS:-$HOME/.cache/lendhouse}/solana-release/bin" "$work/stamp/stamp.so" 2>"$work/stamp.err" || { tail -20 "$work/stamp.err" >&2; exit 1; }
mkdir "$work/proved"
for program in $programs; do cp "$work/$program/$program.so" "$work/proved"; done
solana/deploy.sh "$work"/proved/*.so
for program in $programs; do PROVED=1 programs/"$program"/test.sh "$work/proved" "$work/$program-tests"; done

echo "== The programs, built by Rust's compiler"
tests/rustc/test.sh "$out"

[ ! -e tests/more.sh ] || tests/more.sh check "$work" "$out"
[ -n "${QUICK:-}" ] || tests/broken.sh "$work"
echo "Everything passed."
