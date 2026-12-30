//! Call the payout contract from your own contract, or run the real one in your tests.
//!
//! The functions, errors and hashes are explained in `contract/INTERFACE.md`.
#![no_std]

mod contract {
    soroban_sdk::contractimport!(
        file = "bankfile.wasm",
        sha256 = "6f54e931fa3aa96b2c8bba1ce23a6150dd5fff3481e0f08680d37bcdcdba32b7"
    );
}

pub use contract::*;
