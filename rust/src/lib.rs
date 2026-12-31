// Made by tools/to_rust.py from the proved kernel/src/lib.rt. Change that one.
//! The lending kernel: how pools, collateral and debts change, and when they may. It allocates nothing, and knows
//! nothing of the program around it. docs/kernel.md has the rules.
#![no_std]
#![forbid(unsafe_code)]

pub mod codes;
pub mod ledger;
