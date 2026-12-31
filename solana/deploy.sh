#!/bin/bash
# Deploys programs to a local validator with Solana's own tool, as one would to a real network, reads each back, and compares.
# The other tests put programs into the validator without that, and so didn't notice that the old ones, SBPF v0, are refused.
#
#   solana/deploy.sh PROGRAM.so...     needs `tools/setup.sh solana` first
#
# The keys are made for this run, on this machine, and are worth nothing.
set -euo pipefail
bin=${LENDHOUSE_TOOLCHAINS:-$HOME/.cache/lendhouse}/solana-release/bin
work=$(mktemp -d) url=http://127.0.0.1:19199
validator=
trap '[ -z "$validator" ] || { kill $validator; wait $validator 2>/dev/null || true; }; rm -rf "$work"' EXIT
"$bin/solana-keygen" new --silent --no-bip39-passphrase --outfile "$work/payer.json" >/dev/null
"$bin/solana-test-validator" --reset --quiet --bind-address 127.0.0.1 --rpc-port 19199 --faucet-port 20099 \
  --mint "$("$bin/solana-keygen" pubkey "$work/payer.json")" --ledger "$work/ledger" >"$work/validator.log" 2>&1 &
validator=$!
export NO_PROXY=127.0.0.1 no_proxy=127.0.0.1
solana() { "$bin/solana" --config "$work/config.yml" --url $url --keypair "$work/payer.json" "$@"; }
ready=
for _ in $(seq 90); do if [ "$(solana slot 2>/dev/null || echo 0)" -ge 2 ]; then ready=1; break; fi; sleep 1; done
[ -n "$ready" ] || { tail -5 "$work/validator.log" >&2; echo "the validator isn't there" >&2; exit 1; }
for program in "$@"; do
  "$bin/solana-keygen" new --silent --no-bip39-passphrase --force --outfile "$work/program.json" >/dev/null
  solana program deploy --use-rpc --program-id "$work/program.json" "$program" >"$work/deploy.log" 2>&1 ||
    { echo "refused: $program"; tail -5 "$work/deploy.log"; exit 1; }
  solana program dump "$("$bin/solana-keygen" pubkey "$work/program.json")" "$work/back.so" >/dev/null
  cmp --bytes="$(stat -c %s "$program")" "$program" "$work/back.so"
  echo "deployed $(sha256sum "$program" | cut -d' ' -f1), $(stat -c %s "$program") bytes, for $(solana rent "$(stat -c %s "$program")" --lamports | grep -o '[0-9]* lamports')"
done
