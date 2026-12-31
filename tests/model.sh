#!/bin/bash
# Checks the model from nothing: a clean cache, both AnTT kernels, the pinned statements, the traces
# of the reference ledger, and that broken copies of the model are refused.
#
#   tests/model.sh        needs `tools/setup.sh antt` first
set -euo pipefail
cd "$(dirname "$0")/.."
bin=$PWD/.toolchain/antt/target/release
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
export ANTT_CACHE_DIR=$work/cache
mkdir -p "$ANTT_CACHE_DIR"

echo "== The model, from a clean cache"
for model in kernel/model solana/accounts/model programs/*/model; do
  (cd "$model" && "$bin/antt" check src) >"$work/log" 2>&1 || { cat "$work/log"; exit 1; }
  echo "$model: $(tail -1 "$work/log")"
  if grep -E '[1-9][0-9]* with holes' "$work/log"; then exit 1; fi
done

echo "== Both kernels, without axioms"
"$bin/antt-core" --kernel both --allow-native-ext nat "$ANTT_CACHE_DIR" | tail -3

echo "== The table of theorems"
python3 tools/theorems.py check "$ANTT_CACHE_DIR"

echo "== The model against the reference ledger"
mkdir -p "$work/traces/src"
cat >"$work/traces/antt-project.json" <<JSON
{
  "name": "traces",
  "mounts": {
    "lendhouse": "$PWD/kernel/model",
    "std": "$PWD/.toolchain/antt/lib",
    "native": "$PWD/.toolchain/antt/lib/native"
  },
  "native-extensions": ["nat"]
}
JSON
python3 tools/cross_traces.py "$work/traces/src/Lib.antt" --seed "${SEED:-24}" --steps "${STEPS:-5000}" | tail -2
(cd "$work/traces" && "$bin/antt" check src) >"$work/log" 2>&1 || { tail -20 "$work/log"; exit 1; }
tail -1 "$work/log"
"$bin/antt-core" --kernel both --allow-native-ext nat "$ANTT_CACHE_DIR" | tail -1

echo "== The reference ledgers by themselves"
for seed in 0 1 2 3; do
  printf "%s\n" $((${SEED:-24} + seed)) "$((${SEED:-24} + seed)) --resets"
done | xargs -P4 -L1 sh -c 'python3 tests/cross_margin_reference.py --steps 100000 --seed "$@" >"$0-$1$2" || { grep -v "^  (" "$0-$1$2"; exit 1; }' "$work/ledger"
tail -qn1 "$work"/ledger-* | sort | uniq -c
python3 tests/test_cross_margin_attacks.py 2>&1 | tail -3
for ledger in programs/*/ledger.sh; do
  [ ! -e "$ledger" ] || { echo "-- $ledger"; "$ledger"; }
done

echo "== Broken copies"
python3 tools/mutations.py

echo "All checks passed."
