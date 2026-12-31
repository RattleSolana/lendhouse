# What the programs' test.sh have in common. They source it, with the folder of the built programs and one for the results:
#
#   source tests/run.sh BUILDS [OUT]
#
# BUILDS has each program as NAME.so. PROVED=1 says that they are the proved files, which cost more to run than those from Rust's
# compiler. This needs `tools/setup.sh solana`, and Rust with crates.io. It goes to the repository's root.
cd "$(dirname "${BASH_SOURCE[0]}")/.."
root=${LENDHOUSE_TOOLCHAINS:-$HOME/.cache/lendhouse}
builds=$(realpath "$1")
out=$(realpath -m "${2:-$(mktemp -d)/results}")
mkdir "$out"
export PLATFORM_TOOLS=$root/platform-tools
bin=$root/runner/release release=$root/solana-release/bin
port=18899 url=http://127.0.0.1:18899
KERNEL=7tc6Qq3o1k4MJGXQjpcSH5mQKNawtJQC5ycSG7iJ8eZ5 # the address that the runners give to `@program`
(cd tests/runner && cargo build --release --locked --target-dir "$root/runner")

# both FUNCTION: FUNCTION TOKEN-PROGRAM for each of the two token programs, at once. What it says goes to OUT/TOKEN-PROGRAM.err.
both() {
  local jobs=() job token failed=
  for token in p-token spl-token; do "$1" $token 2>"$out/$token.err" & jobs+=("$! $token"); done
  for job in "${jobs[@]}"; do
    wait "${job% *}" || { echo "${job#* } failed" >&2; tail -20 "$out/${job#* }.err" >&2; failed=1; }
  done
  [ -z "$failed" ] || exit 1
}

# start NAME [OPTIONS OF THE VALIDATOR]: a fresh validator at $url, whose log is OUT/NAME.log. `stop` ends it.
start() {
  local log=$out/$1.log slot
  stop
  ledger=$(mktemp -d)
  "$release/solana-test-validator" --reset --quiet --warp-slot 100000 --bind-address 127.0.0.1 --rpc-port $port \
    --faucet-port 19900 --ledger "$ledger/ledger" "${@:2}" >"$log" 2>&1 &
  validator=$!
  for _ in $(seq 60); do
    slot=$(curl -sS --noproxy '*' -X POST -H 'content-type: application/json' -d '{"jsonrpc":"2.0","id":1,"method":"getSlot"}' "$url" 2>/dev/null |
      python3 -c 'import json, sys; print(json.load(sys.stdin)["result"])' 2>/dev/null || echo 0)
    [ "$slot" -lt 2 ] || return 0
    kill -0 $validator || break
    sleep 1
  done
  tail "$log" >&2
  exit 1
}
stop() {
  [ -n "${validator:-}" ] || return 0
  kill "$validator" 2>/dev/null || true
  wait "$validator" 2>/dev/null || true
  rm -rf "$ledger"
  validator=
}
trap stop EXIT
