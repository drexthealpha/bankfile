//! Call the payout contract from your own contract, or run the real one in your tests.
//!
//! The functions, errors and hashes are explained in `contract/INTERFACE.md`.
#![no_std]

mod contract {
    soroban_sdk::contractimport!(
        file = "bankfile.wasm",
        sha256 = "a823a3bea913395b055bfd66c0f35db28bcdfac539a9f564731a0c95eb2eb0d3"
    );
}

pub use contract::*;
