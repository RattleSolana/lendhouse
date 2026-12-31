#!/bin/bash
# The checks that need only Python and Rust: a few minutes on an ordinary machine. GitHub runs this on every push.
# It proves nothing. The proofs, the programs for Solana and the broken copies are in check.sh.
#
#   tests/quick.sh        STEPS and SEEDS change how much of the Rust crate's test is run
set -euo pipefail
cd "$(dirname "$0")/.."
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

echo "== Each layer uses only those below it, and the documents' links lead somewhere"
python3 tools/layers.py
python3 tools/links.py

echo "== The reference ledger, and attacks on it"
python3 tests/cross_margin_reference.py --steps 100000 --seed 24 | tail -1
python3 tests/cross_margin_reference.py --steps 100000 --seed 24 --resets | tail -1
python3 tests/test_cross_margin_attacks.py

echo "== The Rust crate is the kernel's source, and agrees with the reference ledger"
python3 tools/to_rust.py --check kernel/src rust/src
for seed in ${SEEDS:-1 2}; do
  python3 tests/crate_steps.py --steps "${STEPS:-50000}" --seed "$seed" >"$work/steps"
  LEDGER_STEPS=$work/steps CARGO_TARGET_DIR=$work/crate cargo test --quiet --locked --manifest-path rust/Cargo.toml
done
echo "The quick checks passed. Nothing was proved."
