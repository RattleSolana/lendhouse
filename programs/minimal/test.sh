#!/bin/bash
# Tests a build of the lending circle against the reference ledger: in LiteSVM with both token programs, and on a local validator.
#
#   programs/minimal/test.sh BUILDS [OUT]     as tests/run.sh says
#
# CIRCLE_STEPS and VALIDATOR_CIRCLE_STEPS say how many random steps there are.
set -euo pipefail
source "$(dirname "$0")/../../tests/run.sh" "$@"
elf=$builds/minimal.so test=programs/minimal/tests/test_circle.py

echo "== The lending circle in LiteSVM, both token programs"
one() {
  python3 $test --elf "$elf" --runner "$bin/litesvm" --token-program "$1" --steps "${CIRCLE_STEPS:-40000}" --seed ${#1} >"$out/ledger-$1.log"
}
both one
cat "$out"/ledger-{p,spl}-token.log

echo "== The lending circle on a local validator"
start validator --bpf-program $KERNEL "$elf"
python3 $test --elf "$elf" --runner "$bin/validator" --rpc $url --steps "${VALIDATOR_CIRCLE_STEPS:-300}" --each 150 --wrong-every 0 |
  tee "$out/validator-run.log"
echo "All tests passed for the circle $(sha256sum "$elf" | cut -d' ' -f1). Results: $out"
