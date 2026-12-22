//! Call the payout contract from your own contract, or run the real one in your tests.
//!
//! The functions, errors and hashes are explained in `contract/INTERFACE.md`.
#![no_std]

mod contract {
    soroban_sdk::contractimport!(
        file = "bankfile.wasm",
        sha256 = "1ef6434d935298654b2a414805d392ad87c93e721bbe705d0d2d7cf37e2cdade"
    );
}

pub use contract::*;
