#!/bin/bash
# Compiles a program with the backend for Solana, from its source alone: no proof is made or needed.
#
#   solana/trial/compile.sh WORK MAIN CRATE..      MAIN and each CRATE as name=FOLDER[,name below]..
#
# WORK gets WORK/MAIN.so. Each crate comes after those that it uses. This is for tests before there is a proof:
# ../prove.sh takes the program from Rattle's theorem instead.
set -euo pipefail
here=$(dirname "$(realpath "$0")") root=$(realpath "$(dirname "$0")/../..")
work=$(realpath -m "$1") main=$2; shift 2
rattle=$(realpath "$root/.toolchain/rattle")
export ANTT=$rattle/build/cargo/release/antt ANTT_CACHE_DIR=$work/cache LC_ALL=C
mkdir -p "$work/cache"
"$root/tools/bazel.sh" build --check_visibility=false //solana/mir-ids:mir_ids @rattle//compiler/cli/listing
listing=$root/bazel-bin/external/rattle+/compiler/cli/listing/listing

# The MIR of the program and of all below it, as one file
rm -rf "$work"/{tree,p} && mkdir -p "$work"/{tree/library,p/src}
for crate in core os access global alloc heap std; do
  mkdir "$work/tree/library/$crate" && cp -rL "$rattle/library/$crate/src" "$work/tree/library/$crate"
done
own=()
for crate in "$@" "$main"; do
  name=${crate%%=*} rest=${crate#*=}
  folder=${rest%%,*} below=${rest#"$folder"}
  mkdir -p "$work/tree/$folder" && cp -rL "$root/$folder/src" "$work/tree/$folder"
  file=lib; [ "$crate" != "$main" ] || file=main
  own+=("$name=$folder/src/$file.rt,core,std$below")
done
words=$(cd "$rattle"; source bootstrap/steps.sh > /dev/null 2>&1
  for crate in $(crates library/std); do
    echo "$(name "$crate")=$(root "$crate")$(for below in $(dependencies "$crate"); do printf ,%s "$(name "$below")"; done)"
  done)
cd "$work/tree"
find . -name '*.rt' -printf '%P\n' | sort | tar c --format=ustar -T - |
  "$listing" mir --library-crates core,os,access,heap,global,alloc,std $words "${own[@]}" > "$work/p/mir"

# What `main` needs of it, as antt's modules
cd "$work/p"
"$root/bazel-bin/solana/mir-ids/mir_ids" < mir > ids
sed 1d ids > crates.all
"$listing" terms crates.all < mir > all.listing
python3 -I "$here/prune.py"
"$listing" terms crates.used < mir > used.listing
recheck=$rattle/bootstrap/recheck
eval "$(sed -n '/^mounts() {/,/^}/p;/^project() {/,/^}/p' "$recheck/recheck.sh")"
{ mounts "$rattle/bootstrap/proof" "$rattle/logic/generated"; echo "\"Solana\": \"$root/solana/backend\","; } | sort -u | project Build src > antt-project.json
cp "$recheck/Terms.antt" src
printf 'pub mod %s\n' Terms Whole Crates Indices > src/Lib.antt
awk -v crates="$(grep -oE '^"Quoted-[0-9]+.code' used.listing | tr -d '"' | paste -sd' ')" \
  -v terms=RattleGenerated.Terms -f "$recheck/quote.awk" used.listing
cat > src/Whole.antt << END
from Build.Indices use value as indices
from Prim.Native.Nat use ℕ
from RattleMini.Index use source_of
from RattleMini.Source use Source

abbrev pub value : (main : ℕ) → Source
value = source_of (record { max_type_depth = 128 }) indices
END

python3 -I "$here/link.py" "$work/p" "$(head -1 ids | cut -d' ' -f1)" "$work/${main%%=*}.so"
