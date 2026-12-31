#!/bin/bash
# The second half of prove.sh, which judges what the first one made.
#
#   joined/judge.sh PROGRAM WORK
#
# It turns WORK/PROGRAM.linked into WORK/PROGRAM.so if AnTT's kernel accepts that this very file meets the claim. The
# kernel looks at everything again but for the scripts. joined/broken.py checks that it refuses what it should.
set -euo pipefail
shopt -s inherit_errexit
here=$(dirname "$(realpath "$0")")/.. program=$1
root=$(realpath "$here/..")
source "$here/joined/tools.sh"
cd "$2"
rm -rf "$program.so" {claim,careful,stated,only,needed}.cache happens.core.antt ./*.listing
mapfile -t caches < caches
# A cache that is a link, or has a device, could change while it is read.
odd=$(for cache in "${caches[@]}"; do find "$(realpath "$cache")" ! -type f ! -type d ! -type l -print -quit; done)
[ -z "$odd" ] || { echo "error: $odd isn't a file" >&2; exit 1; }

echo "== The claim keeps every call outside of the program's memory"
check claim.cache claim/Claim/src/All.antt
mention claim 1 '"RattleLinuxInputs.Inputs.Inputs" → "RattleGuarantees.Guarantee.Claim" {0, 0}' '"Claim.Wanted.claim"' > claim.core.antt
judge --show Listing.claim claim.cache claim.core.antt > claim.listing
cp -r claim.cache careful.cache
check careful.cache careful/src/All.antt
# What is proved besides, of the assumptions
while read -r name; do
  judge --show "$name" careful.cache > beside.listing
  grep -q "^-- it rests on .*; axioms: none$" beside.listing || { echo "error: $name uses an axiom" >&2; exit 1; }
done < <(cat "$own/beside" 2> /dev/null || true)
shown=(--show Listing.claim) listings=(claim)
if [ -e careful/src/Chain.antt ]; then
  # What is proved of the file itself, in terms of Solana's machine and its chain
  mention happens 1 '"std.List.Defs.List" {0} "Prim.Native.Nat.ℕ" → Type 0' '"Keeps.Chain.IsRight"' > happens.core.antt
  python3 -I "$here/needed.py" stated.cache happens.core.antt -- careful.cache
  judge --show Listing.happens stated.cache/0 happens.core.antt > happens.listing
  shown+=(--show Listing.happens --show Final.is_right) listings+=(happens)
fi

echo "== The backend's proof, for exactly this program"
python3 -I "$here/bytes.py" "$program.linked" > src/Bytes.antt
check build.cache src/All.antt
python3 -I "$here/opened.py" build.cache "$(grep -c '^abbrev pub words' src/Pieces.antt)" > pieces.core.antt
judge build.cache pieces.core.antt > pieces.listing

echo "== All of it together, without axioms"
mkdir only.cache
cp claim.cache/Claim.Wanted.oantt careful.cache/Keeps.*.oantt only.cache
terms=(claim.core.antt $(ls happens.core.antt 2> /dev/null || true) {pieces,final}.core.antt)
python3 -I "$here/needed.py" needed.cache "${terms[@]}" -- build.cache "${caches[@]}" only.cache
judge "${shown[@]}" --show Final.is_proved $(ls -d needed.cache/* | sort -V) "${terms[@]}" > final.listing
[ "$(tail -1 final.listing)" = passed ] || { echo "error: the kernel didn't pass it" >&2; exit 1; }

echo "== The claim is the one of the source"
items() {
  sed '1,/^native extensions enabled/d' "$1" | awk -v RS= '{ gsub(/\n/, " ¶ "); print }' | sort
}
items final.listing > final.items
for listing in "${listings[@]}"; do
  items "$listing.listing" | grep -v "^-- it rests on\|^passed\|^\"Listing.$listing\" " > "$listing.items"
  grep -q "^\"Listing.$listing\" :" "$listing.listing" || { echo "error: $listing has no listing" >&2; exit 1; }
  ! grep -qF 'its body is not printed' "$listing.listing" || { echo "error: $listing is too large to compare" >&2; exit 1; }
  # Whatever it rests on has to be there in the same words.
  [ -z "$(comm -23 "$listing.items" final.items)" ] || {
    comm -23 "$listing.items" final.items | cut -c1-300 >&2
    echo "error: the caches' specs differ from the source's" >&2; exit 1; }
done
[ "$(grep -c "^-- it rests on .*; axioms: none$" final.listing)" = $((${#shown[@]} / 2 + 1)) ] ||
  { echo "error: the proof uses an axiom" >&2; exit 1; }

cp "$program.linked" "$program.so.new"
python3 -I "$here/bytes.py" "$program.so.new" | cmp - src/Bytes.antt
# The same without bytes.py: all numbers of the chunks, in their order
grep '^chunk[0-9]* =' src/Bytes.antt | sed 's/^chunk[0-9]* =//' | grep -o '[0-9]*' | awk '{ printf "%02x", $1 }' | cmp - <(od -An -v -tx1 "$program.so.new" | tr -d ' \n')
mv "$program.so.new" "$program.so"
sha256sum "$program.so"
echo "accepted by AnTT's kernel: ${KERNEL:-new}"
