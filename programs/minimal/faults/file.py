"""Faults of the proved file of the lending circle, for solana/joined/broken.py, which says what each part of them is."""
from broken_places import CAREFUL, SOURCE, WORLD

SPECS = 'claim/Rattle-minimal_solana-specs/src/Lib.antt'
HASH = '3580583913'  # A call of Solana's that the program makes, by its hash
CASES = [
    ("the claim has a call on the program's memory", CAREFUL, 'fine', WORLD, 'HEAP = 0x300000000', 'HEAP = 0x200000000'),
    ("the claim's definitions aren't the program's", SOURCE, "the caches' specs differ", SPECS, r'^TOKENS = 5$', 'TOKENS = 4 + 1'),
    ('the program may be the token program', CAREFUL, 'is_history', 'careful/src/Chain.antt',
     r'^    → \(id ≡ TOKEN → ⊥\)$', '    → (id ≡ TOKEN → id ≡ TOKEN)'),
    ("a vault's signature may come from anybody", CAREFUL, 'is_history', 'careful/src/Chain.antt', r'^      → Unsigned derive \(Circle id S\)', '      → Unsigned derive (λ _. ⊥)'),
    ('two circles may share an address', CAREFUL, 'is_history', 'careful/src/Chain.antt', r'^      → Unshared derive \(Circle id S\)', '      → Unshared derive (λ _. ⊥)'),
    ('the other accounts may have changed', CAREFUL, 'others', 'careful/src/Accounts.antt',
     r'^(  pub others : \(k : Key\)[^\n]*\n(    .*\n)*?.*)S\' k ≡ S k', r"\1S' k ≡ S' k"),
]
