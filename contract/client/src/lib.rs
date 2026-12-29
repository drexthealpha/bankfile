//! Call the payout contract from your own contract, or run the real one in your tests.
//!
//! The functions, errors and hashes are explained in `contract/INTERFACE.md`.
#![no_std]

mod contract {
    soroban_sdk::contractimport!(
        file = "bankfile.wasm",
        sha256 = "afe935db011241bb358c9eb6926ea552bfdf713c37d29cdb81b282e409bf812f"
    );
}

pub use contract::*;
