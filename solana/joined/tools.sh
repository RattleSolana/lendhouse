# Parts of this are Rattle's, from its bootstrap/recheck/recheck.sh, and changed (Copyright 2026 Anthropic PBC, Apache-2.0).
# For prove.sh and judge.sh: the two checkers, and where the program is. `root` is the repository, and `program` its name.
folder=programs/$program/solana crate=${program}_solana
[ -d "$root/$folder" ] || folder=solana/$program crate=$program
own=$root/$folder/claim
rattle=$(realpath "$root/.toolchain/rattle") recheck=$(realpath "$root/.toolchain/rattle/bootstrap/recheck")
export LC_ALL=C ANTT=$rattle/build/cargo/release/antt JOBS=${JOBS:-4}
judge() {
  "$root/.toolchain/antt/target/release/antt-core" --kernel "${KERNEL:-new}" -j "$JOBS" \
    --process-memory "${MEMORY:-12GiB}" --step-limit "${STEPS:-400000000000}" --memory-limit 12GiB \
    --allow-native-ext nat,char,string --allow-axioms Prim.Axiom.lem,Prim.Axiom.ac "$@"
}
check() { # check CACHE FILE
  ANTT_CACHE_DIR=$PWD/$1 "$ANTT" check -j "$JOBS" "$2" > "$1.log" 2>&1 || { grep -v ': note: \|: warning: ' "$1.log" | tail -40 >&2; exit 1; }
}
mention() {
  echo "\"Listing.$1\" : \"std.Path.◌≡◌\" {$2} ($3) ($4) ($4)"
  echo "\"Listing.$1\" = \"std.Path.refl\" {$2} ($3) ($4)"
}
