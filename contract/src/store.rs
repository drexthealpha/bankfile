//! Storage access. Every record is persistent and kept alive.
//!
//! Nothing here uses temporary storage: the network deletes temporary entries,
//! and a deleted "paid" record would let an invoice be paid again. A persistent
//! entry that runs out is archived instead. The network refuses to run a call
//! that touches it until it is restored, so it can never look unpaid.

use soroban_sdk::{panic_with_error, Address, Env, IntoVal, TryFromVal, Val};

use crate::types::{Config, DataKey, Error};

/// One ledger closes about every 5 seconds.
const LEDGERS_PER_DAY: u32 = 24 * 60 * 60 / 5;
pub const CODE_LIFE: u32 = 30 * LEDGERS_PER_DAY;

pub fn config(env: &Env) -> Config {
    env.storage()
        .instance()
        .get(&DataKey::Config)
        .unwrap_or_else(|| panic_with_error!(env, Error::BadSetup))
}

pub fn save_config(env: &Env, config: &Config) {
    env.storage().instance().set(&DataKey::Config, config);
    keep_instance(env);
}

pub fn get<T: TryFromVal<Env, Val>>(env: &Env, key: &DataKey) -> Option<T> {
    env.storage().persistent().get(key)
}

pub fn set<T: IntoVal<Env, Val>>(env: &Env, key: &DataKey, value: &T) {
    env.storage().persistent().set(key, value);
    keep(env, key);
}

pub fn remove(env: &Env, key: &DataKey) {
    env.storage().persistent().remove(key);
}

/// Renews a small record to the longest life the network allows, about 6
/// months, once half is used.
pub fn keep(env: &Env, key: &DataKey) {
    let max = env.storage().max_ttl();
    env.storage().persistent().extend_ttl(key, max / 2, max);
}

/// Keeps the settings and the contract code alive for 30 days.
///
/// This pays rent for the whole code, so it is short, and renewed at most once
/// a day to keep each bill small. Running out is safe: the next call restores
/// both, and until then nothing can be paid.
fn keep_instance(env: &Env) {
    env.storage()
        .instance()
        .extend_ttl(CODE_LIFE - LEDGERS_PER_DAY, CODE_LIFE);
}

/// Loads the settings for a call that may move money or change who is paid.
pub fn config_if_running(env: &Env) -> Result<Config, Error> {
    let config = config(env);
    if config.paused {
        return Err(Error::Paused);
    }
    keep_instance(env);
    Ok(config)
}

/// Checks that `who` is an approver of this company and signed the call.
pub fn require_approver(config: &Config, who: &Address) -> Result<(), Error> {
    if !config.approvers.contains(who) {
        return Err(Error::NotApprover);
    }
    who.require_auth();
    Ok(())
}
