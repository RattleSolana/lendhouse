#!/bin/bash
# Breaks the kernel, the programs and their proofs on purpose, one fault at a time: the prover, and then the tests, have to
# refuse each. The last part of check.sh.
#
#   tests/broken.sh WORK   WORK is the folder of a finished `WORK=... QUICK=1 ./check.sh`
#
# Commit changes of the sources first: this breaks them and puts them back.
set -euo pipefail
work=$(realpath "$1")
cd "$(dirname "$0")/.."
echo "== Broken programs: the prover, and then the tests, have to refuse them"
programs=$(python3 tools/programs.py)
python3 tools/proof_mutations.py kernel
python3 tests/crate_mutations.py
for program in $programs; do python3 tools/proof_mutations.py "$program"; done
for program in $programs; do python3 tests/rustc/mutations.py "$program"; done
for program in stamp $programs; do solana/joined/broken.py "$program" "$work/$program"; done
[ ! -e tests/more.sh ] || tests/more.sh broken "$work"
