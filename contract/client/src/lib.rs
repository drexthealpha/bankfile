//! Call the payout contract from your own contract, or run the real one in your tests.
//!
//! The functions, errors and hashes are explained in `contract/INTERFACE.md`.
#![no_std]

mod contract {
    soroban_sdk::contractimport!(
        file = "bankfile.wasm",
        sha256 = "9b0a62d473981137701cae88e89a084381f22a4b4c46c260b96d039399609e4d"
    );
}

pub use contract::*;
