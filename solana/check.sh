#!/bin/bash
# Checks the proof of the backend for Solana from nothing: a clean cache, both AnTT kernels, no axioms, that
# the model of the machine does as Solana's VM, and that broken copies of the compiler are refused.
#
#   solana/check.sh        needs `tools/setup.sh antt rattle` first, and Rust with crates.io for the VM
set -euo pipefail
cd "$(dirname "$0")"
bin=$PWD/../.toolchain/antt/target/release
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
export ANTT=$bin/antt ANTT_CACHE_DIR=$work/cache
mkdir -p "$ANTT_CACHE_DIR"

accept() { # accept FOLDER WHAT: nothing refused, no hole and no axiom
  (cd "$1" && "$ANTT" check "$2") > "$work/log" 2>&1 || { grep -v ': note: \|: warning: ' "$work/log" | tail -20; exit 1; }
  tail -1 "$work/log"
}

echo "== The compiler and the machine, from a clean cache"
accept machine src
accept backend src

echo "== The model of the machine, against Solana's own VM"
CARGO_TARGET_DIR=$work/vm cargo build --release --locked --quiet --manifest-path machine/test/vm/Cargo.toml
python3 machine/test/compare.py "$work/vm/release/vm" "$work/compared" 300 "${SEED:-1}"

echo "== The proof"
python3 proof/tree.py
accept proof/build src
accept proof/build src/Theorem.antt

echo "== Both kernels, without axioms"
"$bin/antt-core" --kernel both --allow-native-ext nat,char,string "$ANTT_CACHE_DIR" | tail -3

echo "== Broken copies"
python3 proof/broken.py "$work"

echo "The backend's proof holds."
