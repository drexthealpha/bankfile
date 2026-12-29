//! Call the payout contract from your own contract, or run the real one in your tests.
//!
//! The functions, errors and hashes are explained in `contract/INTERFACE.md`.
#![no_std]

mod contract {
    soroban_sdk::contractimport!(
        file = "bankfile.wasm",
        sha256 = "44e9adc5669fc61129662ae7862084a502399b6551db25096b55fa3ede103101"
    );
}

pub use contract::*;
