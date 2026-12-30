//! Call the payout contract from your own contract, or run the real one in your tests.
//!
//! The functions, errors and hashes are explained in `contract/INTERFACE.md`.
#![no_std]

mod contract {
    soroban_sdk::contractimport!(
        file = "bankfile.wasm",
        sha256 = "90ea27a929a57c23f55feea70861175765fdc6f61ee4268e7a5042044fea1b93"
    );
}

pub use contract::*;
