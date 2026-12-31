"""Faults of the proved file of the smallest program, for solana/joined/broken.py, which says what each part of them is."""
from broken_places import CAREFUL, SOURCE

SPECS = 'claim/Rattle-stamp-specs/src/Lib.antt'
HASH = '3580583913'  # A call of Solana's that the program makes, by its hash
CASES = [
    ("the claim has a call on the program's memory", CAREFUL, 'allowed', SPECS, 'CLOCK = 0x300000028', 'CLOCK = 0x200000028'),
    ("the claim's definitions aren't the program's", SOURCE, "the caches' specs differ", SPECS, r'leb 8 \(at 88 head\)',
     'leb 0 (at 88 head)'),
]
