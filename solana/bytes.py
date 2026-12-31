"""Writes a file as an AnTT list, in chunks that add up.

    bytes.py FILE > Bytes.antt
"""
import sys

SIZE = 256

with open(sys.argv[1], 'rb') as file:
    data = file.read()
chunks = [data[at:at + SIZE] for at in range(0, len(data), SIZE)]
print('-- The bytes of the file that is to be proved')
print()
print('from Prim.Native.Nat use ℕ')
print('from std.List use List, [], ◌++◌, ◌∷◌')
# `++` groups to the left, and so many of them would copy the first chunks again and again.
print('\nabbrev all_of : List (List ℕ) → List ℕ')
print('all_of [] = []')
print('all_of (chunk ∷ rest) = chunk ++ all_of rest')
for index, chunk in enumerate(chunks):
    print(f'\nabbrev chunk{index} : List ℕ')
    print(f'chunk{index} = {" ∷ ".join(map(str, chunk))} ∷ []')
print('\nabbrev pub value : List ℕ')
print('value = all_of (' + ' ∷ '.join([f'chunk{index}' for index in range(len(chunks))] + ['[]']) + ')')
