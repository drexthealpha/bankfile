//! Call the payout contract from your own contract, or run the real one in your tests.
//!
//! The functions, errors and hashes are explained in `contract/INTERFACE.md`.
#![no_std]

mod contract {
    soroban_sdk::contractimport!(
        file = "bankfile.wasm",
        sha256 = "795d77be050a9dd7d1b5179926ccef18e5b6ce062c225d82328981163fe6f550"
    );
}

pub use contract::*;
