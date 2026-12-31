#!/bin/bash
# Parts of this are Rattle's, from its bootstrap/recheck/recheck.sh, and changed (Copyright 2026 Anthropic PBC, Apache-2.0).
#
# Makes a program for Solana, and proves that this file meets its claim.
#
#   solana/prove.sh PROGRAM WORK        for example: solana/prove.sh minimal /tmp/minimal
#
# PROGRAM names a folder with a Rattle program, programs/PROGRAM/solana or solana/PROGRAM, and with `claim`:
#
#   Wanted.antt    what the program claims, as anyone has to read it
#   Careful.antt   a proof that the claim only allows calls outside of the program's own memory
#   crates, same   which crates' `specs` the claim uses, and why the compiler's form of it is the same
#   uses           the other crates that the program is made of, and the models that it uses, each after what it uses
#
# WORK gets the program, as WORK/PROGRAM.so, only if the proof is accepted, and all steps between. This follows
# Rattle's bootstrap/recheck/recheck.sh, and uses its parts. This half makes what is to be judged, and
# joined/judge.sh judges it.
#
# KERNEL=both checks it with the kernel that is itself proved too, as should be done for anything that matters. That
# takes about 15 minutes more.
#
# Trusted are the claim with the `specs` that it names, AnTT, Rattle's meaning of MIR, machine/src with its model of
# Solana, `KeepsClaim` and `Meets` in the backend's proof, which say what "meets" is, and these two scripts. Not trusted
# are the compiler that proved the program, link.py, needed.py, opened.py and the caches: a fault there only makes the
# proof fail.
set -euo pipefail
shopt -s inherit_errexit
here=$(dirname "$(realpath "$0")") program=$1
root=$(realpath "$here/..")
work=$(realpath -m "$2")
source "$here/joined/tools.sh"
uses="solana/heapless $([ ! -e "$own/uses" ] || cat "$own/uses")"

echo "== The program keeps its contract, says Rattle"
"$root/tools/bazel.sh" build --check_visibility=false "//$folder:$crate" \
  $(for used in $uses; do echo "//$used:$(basename "$used")"; done) 2> "$work.log" ||
  { tail -40 "$work.log" >&2; exit 1; }
rm "$work.log"
bin=$(realpath "$root/bazel-bin")
caches=("$bin/external/rattle+/bazel/checked_linux_logic")
for logic in "$bin"/external/rattle+/compiler/*logic; do [ ! -d "$logic" ] || caches+=("$logic"); done
crates=$(cd "$rattle"; source bootstrap/steps.sh > /dev/null 2>&1; crates library/std)
for used in $crates; do
  for step in contracts theorem; do
    cache=$bin/external/rattle+/$used/${used##*/}.$step.cache
    [ ! -d "$cache" ] || caches+=("$cache")
  done
done
for used in $uses; do
  name=$(basename "$used")
  for step in contracts.cache theorem.cache typing.cache checked; do
    cache=$bin/$used/$name.$step
    [ ! -d "$cache" ] || caches+=("$cache")
  done
done
for step in contracts theorem typing verdict; do
  cache=$bin/$folder/$crate.$step.cache
  [ ! -d "$cache" ] || caches+=("$cache")
done
verdict=${caches[-1]}

mkdir -p "$work" && cd "$work"
rm -rf src claim careful quoted fake ./*.so ./*.linked ./*.cache ./*.listing ./*.antt statics all_statics
printf '%s\n' "${caches[@]}" > caches
mkdir -p src claim careful/src quoted fake/bootstrap/recheck/claims

eval "$(sed -n '/^mounts() {/,/^}/p;/^project() {/,/^}/p' "$recheck/recheck.sh")"
"$rattle/bootstrap/mounts/generate.sh"
python3 "$here/proof/tree.py"

echo "== The claim, from its source"
# claim.sh looks for its files around itself.
cp "$recheck/claim.sh" fake/bootstrap/recheck
ln -s "$recheck/types" fake/bootstrap/recheck/types
for part in logic compiler antt library; do ln -s "$rattle/$part" "fake/$part"; done
ln -s "$here" fake/solana
ln -s "$root/programs" fake/programs
cp "$own/Wanted.antt" "fake/bootstrap/recheck/claims/$program.antt"
cp "$own/crates" "fake/bootstrap/recheck/claims/$program.crates"
# The script takes the libraries of these folders, and knows a library's name by its first letters.
mkdir fake/models
for model in $(grep -s '/model$' "$own/uses" || :); do
  name=$(sed -n 's/.*"name": "\(.*\)".*/\1/p' "$root/$model/antt-project.json")
  ln -s "$root/$model" "fake/models/$name"
  sed -i "s/Rattle\[A/$name|&/" fake/bootstrap/recheck/claim.sh
done
sed -i 's|{logic,|{logic,models,|' fake/bootstrap/recheck/claim.sh
fake/bootstrap/recheck/claim.sh "$program" claim
# `Careful`, and perhaps `Chain` with its proof, here and in the crates that the program uses
for used in $uses "$folder"; do
  for part in "$root/$used"/claim/*.antt; do
    [ ! -e "$part" ] || [ "$(basename "$part")" = Wanted.antt ] || cp "$part" careful/src
  done
done
parts=$(cd careful/src; basename -s .antt -a ./*.antt)
printf 'pub mod %s\n' $parts All > careful/src/Lib.antt
# Only what another module names is cached.
printf 'use Keeps.%s\n' $parts > careful/src/All.antt
{ mounts "$here/proof/build"
  echo "\"Claim\": \"$PWD/claim/Claim\","
  for model in fake/models/*; do [ ! -e "$model" ] || printf '"%s": "%s",\n' "${model##*/}" "$(realpath "$model")"; done
  sed 1s'/.*"mounts"//' claim/Claim/antt-project.json | grep -oE '"[A-Za-z0-9_.]+": "/[^"]*"' | tr -d '":,' | while read -r name path; do
    printf '"%s": "%s",\n' "$name" "$(realpath "$path")"
  done
} | sort -u | project Keeps src > careful/antt-project.json

echo "== The program's MIR, from its proof"
name="[-A-Za-z0-9_.']*"
statement=$(for file in "$verdict"/Program*.oantt; do "$ANTT" print "$file"; done | grep -E "^sealed \"Program$name\.theorem\"")
theorem=$(cut -d'"' -f2 <<< "$statement")
quoted=$(grep -oE "Quoted$name" <<< "$statement" | paste -sd' ')
number() { grep -oE "$1"' \(lit nat \[[0-9a-f ]*' <<< "$statement" | sed 's/.*\[//' | tr ' ' '\n' | tac | paste -sd '' | sed 's/^/0x0/'; }
cp "$verdict"/Quoted*.oantt quoted
{ mounts "$here/proof/build" "$rattle/logic/generated"; } | sort -u | project Build src > antt-project.json
printf 'pub mod %s\n' Terms Loaded Crates Indices Whole Layout Pieces Result Bytes File All > src/Lib.antt
cp "$recheck/Terms.antt" "$here"/joined/{Result,File}.antt src
# Only what another module names is cached.
echo "use Build.File" > src/All.antt
printf 'use Build.Terms\nuse RattleGenerated.Terms as Quoting\nuse RattleGuarantees.Crates\n' > src/Loaded.antt
check terms.cache src/Loaded.antt
code='"RattleGuarantees.Crates.CrateCode"'
mention code 0 "\"std.List.Defs.List\" {0} $code" "$(printf "\"Build.Terms.cons\" $code \"%s\" (" $quoted
  echo "\"Build.Terms.nil\" $code $(printf ')%.0s' $quoted)")" > quoted.core.antt
judge --show Listing.code terms.cache quoted quoted.core.antt | awk -v crates="$quoted" -f "$recheck/quote.awk"
! grep -qvxE '[0-9]+' statics || { echo "error: a static has no id" >&2; exit 1; }
cp statics all_statics
# The caches choose this limit, and the claim holds only at it.
depth=$(sed -En 's/^pub const DEFAULT_TYPE_DEPTH: u32 = ([0-9]+);/\1/p' "$rattle/compiler/limits/src/lib.rt")
[ $(($(number max_type_depth))) = "$depth" ] || { echo "error: the proof isn't for a type depth of $depth" >&2; exit 1; }
cat > src/Whole.antt << END
from Build.Indices use value as indices
from Prim.Native.Nat use ℕ
from RattleLanguage.Limits use CompilationConfig
from RattleMini.Index use source_of
from RattleMini.Source use Source

abbrev pub limits : CompilationConfig
limits = record { max_type_depth = $(number max_type_depth) }

abbrev pub main : ℕ
main = $(number '\)\)')

abbrev pub value : (main : ℕ) → Source
value = source_of limits indices
END

echo "== The program for Solana"
mkdir -p link.cache
ANTT_CACHE_DIR=$PWD/link.cache python3 -I "$here/trial/link.py" "$PWD" "$(number '\)\)')" "$PWD/$program.linked"
target='("RattleSpecs.ThisTarget.targeting" "RattleLanguage.Target.x86_64")'
level=$(sed -En 's/.*main-guarantee" ([0-9]+) ⊔.*/\1/p' <<< "$statement")
proved="($(grep -oE "\"$name\.main-guarantee\"" <<< "$statement") {${level:-0}} $target)"
same=$(< "$own/same")
same=${same//PROVED/"$proved"}
same=${same//TARGET/"$target"}
{
  echo '"Final.theorem" : "Build.Result.Wanted" "Claim.Wanted.claim"'
  echo "\"Final.theorem\" = \"Build.Result.result\" \"Final.starts\" \"Final.each\" $proved \"Claim.Wanted.claim\"" \
    "($same) (\"$theorem\" {0}) \"Keeps.Careful.careful\""
  echo '"Final.is_proved" : "Prim.Unit" {0}'
  echo '"Final.is_proved" = let it : "Build.Result.Wanted" "Claim.Wanted.claim" = "Final.theorem" in' \
    'let file : "Build.File.IsTheFile" = "Final.file" in record {}'
  if [ -e careful/src/Chain.antt ]; then
    echo '"Final.is_right" : "Keeps.Chain.IsRight" "Build.Bytes.value"'
    echo '"Final.is_right" = "Keeps.Happening.is_right" "Build.Result.program" "Build.Whole.main"' \
      '("RattleMiniProof.Linking.Pieces.program_from" "Build.Pieces.pieces") "Build.Bytes.value" "Final.theorem" "Final.file"'
  fi
} > final.core.antt

"$here/joined/judge.sh" "$program" "$work"
echo "$work/$program.so meets $own/Wanted.antt, whenever it exits"
