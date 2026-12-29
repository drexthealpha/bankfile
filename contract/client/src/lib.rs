//! Call the payout contract from your own contract, or run the real one in your tests.
//!
//! The functions, errors and hashes are explained in `contract/INTERFACE.md`.
#![no_std]

mod contract {
    soroban_sdk::contractimport!(
        file = "bankfile.wasm",
        sha256 = "c61e047c37962a706387c94d39074471009df626c3bee87bb9c86a2db9554174"
    );
}

pub use contract::*;
