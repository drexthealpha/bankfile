//! Call the payout contract from your own contract, or run the real one in your tests.
//!
//! The functions, errors and hashes are explained in `contract/INTERFACE.md`.
#![no_std]

mod contract {
    soroban_sdk::contractimport!(
        file = "bankfile.wasm",
        sha256 = "01161b342c636a3febc4d894a63cd06c9dca5a40a7dd983b6e73a2706e37440a"
    );
}

pub use contract::*;
