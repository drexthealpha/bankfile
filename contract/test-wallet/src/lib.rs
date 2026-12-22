//! A contract wallet with one ed25519 key. For tests only.
#![no_std]

use soroban_sdk::{
    auth::{Context, CustomAccountInterface},
    contract, contracterror, contractimpl,
    crypto::Hash,
    symbol_short, BytesN, Env, Symbol, Vec,
};

const OWNER: Symbol = symbol_short!("owner");

#[contracterror]
#[derive(Copy, Clone, Debug, PartialEq)]
#[repr(u32)]
pub enum WalletError {
    NoOwner = 1,
}

#[contract]
pub struct TestWallet;

#[contractimpl]
impl TestWallet {
    pub fn __constructor(env: Env, owner: BytesN<32>) {
        env.storage().instance().set(&OWNER, &owner);
    }
}

#[contractimpl]
impl CustomAccountInterface for TestWallet {
    type Signature = BytesN<64>;
    type Error = WalletError;

    #[allow(non_snake_case)]
    fn __check_auth(
        env: Env,
        payload: Hash<32>,
        signature: BytesN<64>,
        _contexts: Vec<Context>,
    ) -> Result<(), WalletError> {
        let owner: BytesN<32> = env
            .storage()
            .instance()
            .get(&OWNER)
            .ok_or(WalletError::NoOwner)?;
        env.crypto()
            .ed25519_verify(&owner, &payload.into(), &signature);
        Ok(())
    }
}
