//! Call the payout contract from your own contract, or run the real one in your tests.
//!
//! The functions, errors and hashes are explained in `contract/INTERFACE.md`.
#![no_std]

mod contract {
    soroban_sdk::contractimport!(
        file = "bankfile.wasm",
        sha256 = "a2df9fc096da5ace5fb42c4cc8ef28013ec19340f26386f3247b5e1bd5d3bcf3"
    );
}

pub use contract::*;
