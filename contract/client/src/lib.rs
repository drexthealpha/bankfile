//! Call the payout contract from your own contract, or run the real one in your tests.
//!
//! The functions, errors and hashes are explained in `contract/INTERFACE.md`.
#![no_std]

mod contract {
    soroban_sdk::contractimport!(
        file = "bankfile.wasm",
        sha256 = "ec54604aa9334224dc79c1164c21318362aa428240c3ec3fb77bcf3547f5b3d7"
    );
}

pub use contract::*;
