//! Storage access. Every record is persistent, and none is renewed.
//!
//! Nothing here uses temporary storage: the network deletes temporary entries,
//! and a deleted "paid" record would let an invoice be paid again. A persistent
//! entry that is not used for longer than the network's shortest life (7 days
//! on testnet, 120 on mainnet) is archived instead. The network refuses to run
//! a call that touches it until it is restored, so it can never look unpaid.
//!
//! Rent is most of what a payment costs, and few records are needed again. So
//! the contract pays for no longer life than it must, and a call that does need
//! an archived entry restores it and pays for it then.

use soroban_sdk::{panic_with_error, token::TokenClient, Address, Env, IntoVal, TryFromVal, Val};

use crate::types::{Config, DataKey, Error};

pub fn config(env: &Env) -> Config {
    env.storage()
        .instance()
        .get(&DataKey::Config)
        .unwrap_or_else(|| panic_with_error!(env, Error::BadSetup))
}

pub fn save_config(env: &Env, config: &Config) {
    env.storage().instance().set(&DataKey::Config, config);
}

pub fn get<T: TryFromVal<Env, Val>>(env: &Env, key: &DataKey) -> Option<T> {
    env.storage().persistent().get(key)
}

pub fn set<T: IntoVal<Env, Val>>(env: &Env, key: &DataKey, value: &T) {
    env.storage().persistent().set(key, value);
}

pub fn remove(env: &Env, key: &DataKey) {
    env.storage().persistent().remove(key);
}

/// Changes how much money is set aside, and returns all of it.
pub fn add_aside(env: &Env, more: i128) -> Result<i128, Error> {
    let all = aside(env).checked_add(more).ok_or(Error::Overflow)?;
    if more != 0 {
        set(env, &DataKey::SetAside, &all);
    }
    Ok(all)
}

pub fn aside(env: &Env) -> i128 {
    get(env, &DataKey::SetAside).unwrap_or(0)
}

/// Refuses to take `amount` out when the contract does not hold that much
/// besides what is set aside.
pub fn cover(env: &Env, token: &Address, amount: i128) -> Result<(), Error> {
    let needed = aside(env).checked_add(amount).ok_or(Error::Overflow)?;
    let here = env.current_contract_address();
    if TokenClient::new(env, token).balance(&here) < needed {
        return Err(Error::NotCovered);
    }
    Ok(())
}

/// Loads the settings for a call that may move money or change who is paid.
pub fn config_if_running(env: &Env) -> Result<Config, Error> {
    let config = config(env);
    if config.paused {
        return Err(Error::Paused);
    }
    Ok(config)
}
