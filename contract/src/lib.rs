//! Pays a company's suppliers from approved bank payment files.
//!
//! The company sends tokens to this contract. A server turns a bank file into
//! lines, people approve the hash of all lines, and the contract pays each line
//! at most once. The server is not trusted: it cannot change a line, pay an
//! invoice twice, or choose where money goes.
//!
//! No names, bank accounts or invoice texts are stored, only keyed hashes.
//! See INTERFACE.md for how the hashes are made.
#![no_std]

mod approvers;
mod early;
mod merkle;
mod parts;
mod payments;
mod people;
mod store;
mod suppliers;
mod types;

#[cfg(test)]
mod test;

use soroban_sdk::{contract, contractimpl, Address, BytesN, Env, Vec};

use payments::paid_record;
use people::change_of_people;
use suppliers::linked_payee;
pub use types::*;

/// Longest life of a batch approval, in seconds (180 days): bills are approved
/// long before they are due.
pub const MAX_APPROVAL_TIME: u64 = 180 * 24 * 60 * 60;

/// Most invoices one payment line may cover.
pub const MAX_KEYS: u32 = 20;
/// The most unpaid parts that one bill can have.
pub const MOST_PARTS: i128 = 20;
/// Longest that a pause holds back a part of a bill after its day, in seconds
/// (7 days): it is not the company's money any more.
pub const MAX_PAUSE: u64 = 7 * 24 * 60 * 60;

#[contract]
pub struct BankFile;

#[contractimpl]
impl BankFile {
    /// Sets the company's people, its token, how much one person may
    /// approve alone within a time window, and the wait before a change of a
    /// supplier's address or of the people is used.
    pub fn __constructor(
        env: Env,
        people: Vec<Person>,
        token: Address,
        limit: i128,
        change_wait: u64,
        window: u64,
    ) -> Result<(), Error> {
        if approvers::check(&people).is_err() || limit < 0 || change_wait == 0 || window == 0 {
            return Err(Error::BadSetup);
        }
        let config = Config {
            people,
            token,
            limit,
            change_wait,
            window,
            paused: false,
        };
        store::save_config(&env, &config);
        Ok(())
    }

    // ---- Views ----

    /// What was paid on a key.
    // All zero when nothing was.
    pub fn paid(env: Env, key: BytesN<32>) -> Paid {
        paid_record(&env, &key)
    }

    /// The address a supplier is paid at.
    pub fn payee(env: Env, payee_hash: BytesN<32>) -> Option<Address> {
        linked_payee(&env, &payee_hash).ok().map(|p| p.address)
    }

    /// Who vouched for this supplier. That person's approval alone does not
    /// pay it.
    pub fn linked_by(env: Env, payee_hash: BytesN<32>) -> Option<Address> {
        linked_payee(&env, &payee_hash).ok().map(|p| p.linked_by)
    }

    /// Who ordered from this supplier, while the code is not used yet.
    pub fn vouched(env: Env, payee_hash: BytesN<32>) -> Option<Vouch> {
        store::get(&env, &DataKey::Vouch(payee_hash))
    }

    /// The parts of a bill that its supplier paid others with. The contract
    /// keeps the money of the unpaid ones for them, and for nothing else.
    pub fn set_aside(env: Env, key: BytesN<32>) -> Option<PassedOn> {
        parts::of_key(&env, key)
    }

    /// The money that is set aside for parts of this supplier's bills, and the
    /// most that it may be.
    pub fn aside_of(env: Env, payee_hash: BytesN<32>) -> Aside {
        store::aside_of(&env, &payee_hash)
    }

    /// All the money that is set aside now.
    pub fn all_set_aside(env: Env) -> i128 {
        store::aside(&env)
    }

    pub fn batch(env: Env, batch_root: BytesN<32>) -> Option<Batch> {
        store::get(&env, &DataKey::Batch(batch_root))
    }

    /// The waiting address change of a supplier.
    pub fn change(env: Env, payee_hash: BytesN<32>) -> Option<Change> {
        store::get(&env, &DataKey::Change(payee_hash))
    }

    /// The waiting change of the people that names exactly these people.
    pub fn approver_change(
        env: Env,
        remove: Option<Address>,
        add: Option<Person>,
    ) -> Option<ApproverChange> {
        store::get(&env, &change_of_people(&env, &remove, &add))
    }

    /// The largest batch that one person may approve alone now.
    pub fn left_for_one(env: Env) -> i128 {
        approvers::left_for_one(&env, &store::config(&env))
    }

    /// The unused permission for one more payment on a key.
    pub fn repeat(env: Env, key: BytesN<32>) -> Option<Repeat> {
        store::get(&env, &DataKey::Repeat(key))
    }

    pub fn config(env: Env) -> Config {
        store::config(&env)
    }

    /// The hash of a line as the contract will check it.
    // The proof is ignored.
    pub fn line_hash(env: Env, line: Line) -> Result<BytesN<32>, Error> {
        let payee = linked_payee(&env, &line.payee_hash)?.address;
        Ok(merkle::leaf(
            &env,
            &line,
            &payee,
            &store::config(&env).token,
        ))
    }
}

/// When a change may be used, once the request for it is complete.
fn wait_if(env: &Env, config: &Config, complete: bool) -> Result<Option<u64>, Error> {
    if !complete {
        return Ok(None);
    }
    let ready_at = env.ledger().timestamp().checked_add(config.change_wait);
    ready_at.map(Some).ok_or(Error::Overflow)
}

fn require_wait_over(env: &Env, ready_at: Option<u64>) -> Result<(), Error> {
    match ready_at {
        Some(ready_at) if env.ledger().timestamp() >= ready_at => Ok(()),
        _ => Err(Error::TooEarly),
    }
}
