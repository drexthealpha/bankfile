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

mod merkle;
mod store;
mod types;

#[cfg(test)]
mod test;

use soroban_sdk::{contract, contractimpl, token::TokenClient, Address, BytesN, Env, Vec};

pub use types::*;

/// Longest life of a batch approval, in seconds (30 days).
pub const MAX_APPROVAL_TIME: u64 = 30 * 24 * 60 * 60;

/// Most invoices one payment line may cover.
pub const MAX_KEYS: u32 = 20;

#[contract]
pub struct BankFile;

#[contractimpl]
impl BankFile {
    /// Sets the company's approvers, its token, the total above which two
    /// people must approve, and the wait before an address change is used.
    pub fn __constructor(
        env: Env,
        approvers: Vec<Address>,
        token: Address,
        limit: i128,
        change_wait: u64,
    ) -> Result<(), Error> {
        let repeated = approvers
            .iter()
            .enumerate()
            .any(|(i, a)| approvers.first_index_of(&a) != Some(i as u32));
        if approvers.len() < 2 || repeated || limit < 0 || change_wait == 0 {
            return Err(Error::BadSetup);
        }
        let config = Config {
            approvers,
            token,
            limit,
            change_wait,
            paused: false,
        };
        store::save_config(&env, &config);
        Ok(())
    }

    // ---- Payees ----

    /// Links a supplier to its first address.
    // The supplier signs to show it controls the address, and one approver
    // signs for the company.
    pub fn link_payee(
        env: Env,
        payee_hash: BytesN<32>,
        address: Address,
        approver: Address,
    ) -> Result<(), Error> {
        let config = store::config_if_running(&env)?;
        if address == approver {
            return Err(Error::SamePerson);
        }
        store::require_approver(&config, &approver)?;
        address.require_auth();

        let key = DataKey::Payee(payee_hash.clone());
        if store::get::<Address>(&env, &key).is_some() {
            return Err(Error::AlreadyLinked);
        }
        store::set(&env, &key, &address);
        PayeeLinked {
            payee_hash,
            address,
            approver,
        }
        .publish(&env);
        Ok(())
    }

    /// Asks to move a supplier to a new address.
    // The supplier's old address may ask alone. Otherwise two approvers
    // must each make the same request. The wait starts when the request is
    // complete.
    pub fn request_change(
        env: Env,
        payee_hash: BytesN<32>,
        new: Address,
        by: Address,
    ) -> Result<(), Error> {
        let config = store::config_if_running(&env)?;
        let old = linked_address(&env, &payee_hash)?;
        if new == old || new == env.current_contract_address() {
            return Err(Error::BadAddress);
        }
        let by_supplier = by == old;
        if by_supplier {
            by.require_auth();
        } else {
            store::require_approver(&config, &by)?;
        }

        let key = DataKey::Change(payee_hash.clone());
        let complete = match store::get::<Change>(&env, &key) {
            Some(waiting) if waiting.ready_at.is_some() => return Err(Error::ChangePending),
            _ if by_supplier => true,
            None => false,
            Some(waiting) if waiting.new != new => return Err(Error::ChangePending),
            Some(waiting) if waiting.by == by => return Err(Error::SamePerson),
            Some(_) => true,
        };
        let ready_at = if complete {
            let ready_at = env.ledger().timestamp().checked_add(config.change_wait);
            Some(ready_at.ok_or(Error::Overflow)?)
        } else {
            None
        };
        let change = Change {
            new: new.clone(),
            by: by.clone(),
            ready_at,
        };
        store::set(&env, &key, &change);
        ChangeRequested {
            payee_hash,
            new,
            by,
            ready_at,
        }
        .publish(&env);
        Ok(())
    }

    /// Puts a requested change into use once its wait is over.
    // Anyone may call.
    pub fn apply_change(env: Env, payee_hash: BytesN<32>) -> Result<(), Error> {
        store::config_if_running(&env)?;
        let key = DataKey::Change(payee_hash.clone());
        let change: Change = store::get(&env, &key).ok_or(Error::NoChange)?;
        match change.ready_at {
            Some(ready_at) if env.ledger().timestamp() >= ready_at => (),
            _ => return Err(Error::TooEarly),
        }
        store::set(&env, &DataKey::Payee(payee_hash.clone()), &change.new);
        store::remove(&env, &key);
        ChangeApplied {
            payee_hash,
            address: change.new,
        }
        .publish(&env);
        Ok(())
    }

    /// Stops a waiting change.
    // The old address or any one approver may do it, also while paused.
    pub fn cancel_change(env: Env, payee_hash: BytesN<32>, by: Address) -> Result<(), Error> {
        if by == linked_address(&env, &payee_hash)? {
            by.require_auth();
        } else {
            store::require_approver(&store::config(&env), &by)?;
        }
        let key = DataKey::Change(payee_hash.clone());
        if store::get::<Change>(&env, &key).is_none() {
            return Err(Error::NoChange);
        }
        store::remove(&env, &key);
        ChangeCancelled { payee_hash, by }.publish(&env);
        Ok(())
    }

    // ---- Batches ----

    /// Approves a batch.
    // The first call opens it. A second approver repeats the same numbers.
    // An expired or cancelled batch starts again from no approvals, and
    // keeps its record of what was already paid.
    pub fn approve(
        env: Env,
        batch_root: BytesN<32>,
        total: i128,
        count: u32,
        expires: u64,
        approver: Address,
    ) -> Result<(), Error> {
        let config = store::config_if_running(&env)?;
        store::require_approver(&config, &approver)?;
        if total <= 0 || count == 0 {
            return Err(Error::BadAmount);
        }
        let now = env.ledger().timestamp();
        if expires <= now || expires - now > MAX_APPROVAL_TIME {
            return Err(Error::BadExpiry);
        }

        let key = DataKey::Batch(batch_root.clone());
        let old: Option<Batch> = store::get(&env, &key);
        let (paid_total, paid_count) = old
            .as_ref()
            .map_or((0, 0), |batch| (batch.paid_total, batch.paid_count));
        let batch = match old {
            Some(mut open) if !open.cancelled && now < open.expires => {
                if open.first == approver {
                    return Err(Error::SamePerson);
                }
                if open.second.is_some() {
                    return Err(Error::AlreadyApproved);
                }
                if (open.total, open.count, open.expires) != (total, count, expires) {
                    return Err(Error::BatchMismatch);
                }
                open.second = Some(approver.clone());
                open
            }
            _ => Batch {
                total,
                count,
                expires,
                first: approver.clone(),
                second: None,
                paid_total,
                paid_count,
                cancelled: false,
            },
        };
        store::set(&env, &key, &batch);
        BatchApproved {
            batch_root,
            approver,
            total,
            count,
            expires,
            ready: has_enough_approvals(&batch, &config),
        }
        .publish(&env);
        Ok(())
    }

    /// Allows one more payment on a key that was already paid.
    // It names the exact amount, payee and next sequence number, and works
    // once. It replaces an earlier unused permission for the same key.
    pub fn approve_repeat(
        env: Env,
        key: BytesN<32>,
        seq: u32,
        amount: i128,
        payee_hash: BytesN<32>,
        approver: Address,
    ) -> Result<(), Error> {
        let config = store::config_if_running(&env)?;
        store::require_approver(&config, &approver)?;
        if amount <= 0 {
            return Err(Error::BadAmount);
        }
        let paid = paid_record(&env, &key);
        if paid.count == 0 || seq != next_seq(&paid)? {
            return Err(Error::BadSequence);
        }
        let repeat = Repeat {
            seq,
            amount,
            payee_hash: payee_hash.clone(),
            approver: approver.clone(),
        };
        store::set(&env, &DataKey::Repeat(key.clone()), &repeat);
        RepeatApproved {
            key,
            seq,
            amount,
            payee_hash,
            approver,
        }
        .publish(&env);
        Ok(())
    }

    /// Pays lines of an approved batch.
    // Either every line is paid or none is.
    // Anyone may call: the approvals already fix every payment, so the
    // caller can only decide when an approved line is paid. This lets any
    // server finish the work after a crash.
    pub fn pay(env: Env, batch_root: BytesN<32>, lines: Vec<Line>) -> Result<(), Error> {
        let config = store::config_if_running(&env)?;
        let batch_key = DataKey::Batch(batch_root.clone());
        let mut batch: Batch = store::get(&env, &batch_key).ok_or(Error::BatchNotFound)?;
        if batch.cancelled {
            return Err(Error::BatchCancelled);
        }
        if env.ledger().timestamp() >= batch.expires {
            return Err(Error::BatchExpired);
        }
        if !has_enough_approvals(&batch, &config) {
            return Err(Error::SecondApprovalNeeded);
        }
        if lines.is_empty() {
            return Err(Error::NoLines);
        }

        let token = TokenClient::new(&env, &config.token);
        let from = env.current_contract_address();
        for line in lines.iter() {
            let to = check_line(&env, &config, &batch_root, &line)?;
            record_payment(&env, &batch, &line)?;
            add_to_batch(&mut batch, line.amount)?;
            token.transfer(&from, &to, &line.amount);
            Payment {
                payee_hash: line.payee_hash,
                keys: line.keys,
                seq: line.seq,
                amount: line.amount,
            }
            .publish(&env);
        }
        store::set(&env, &batch_key, &batch);
        Ok(())
    }

    /// Stops the unpaid rest of a batch.
    // Any one approver may do it, also while paused.
    pub fn cancel(env: Env, batch_root: BytesN<32>, approver: Address) -> Result<(), Error> {
        store::require_approver(&store::config(&env), &approver)?;
        let key = DataKey::Batch(batch_root.clone());
        let mut batch: Batch = store::get(&env, &key).ok_or(Error::BatchNotFound)?;
        if batch.cancelled {
            return Err(Error::BatchCancelled);
        }
        batch.cancelled = true;
        store::set(&env, &key, &batch);
        BatchCancelled {
            batch_root,
            approver,
        }
        .publish(&env);
        Ok(())
    }

    // ---- Emergency stop ----

    /// Stops all payments, approvals and payee changes.
    // One approver is enough. Pausing again throws away a first vote to
    // resume.
    pub fn pause(env: Env, approver: Address) -> Result<(), Error> {
        let mut config = store::config(&env);
        store::require_approver(&config, &approver)?;
        config.paused = true;
        store::save_config(&env, &config);
        env.storage().instance().remove(&DataKey::ResumeVote);
        PauseChanged {
            paused: true,
            approver,
        }
        .publish(&env);
        Ok(())
    }

    /// Votes to resume.
    // Work restarts, and the result is true, when a second approver votes.
    pub fn resume(env: Env, approver: Address) -> Result<bool, Error> {
        let mut config = store::config(&env);
        store::require_approver(&config, &approver)?;
        if !config.paused {
            return Err(Error::NotPaused);
        }
        let votes = env.storage().instance();
        match votes.get::<_, Address>(&DataKey::ResumeVote) {
            None => {
                votes.set(&DataKey::ResumeVote, &approver);
                return Ok(false);
            }
            Some(first) if first == approver => return Err(Error::SamePerson),
            Some(_) => votes.remove(&DataKey::ResumeVote),
        }
        config.paused = false;
        store::save_config(&env, &config);
        PauseChanged {
            paused: false,
            approver,
        }
        .publish(&env);
        Ok(true)
    }

    // ---- Views ----

    /// What was paid on a key.
    // All zero when nothing was.
    pub fn paid(env: Env, key: BytesN<32>) -> Paid {
        paid_record(&env, &key)
    }

    /// The address a supplier is paid at.
    pub fn payee(env: Env, payee_hash: BytesN<32>) -> Option<Address> {
        store::get(&env, &DataKey::Payee(payee_hash))
    }

    pub fn batch(env: Env, batch_root: BytesN<32>) -> Option<Batch> {
        store::get(&env, &DataKey::Batch(batch_root))
    }

    /// The waiting address change of a supplier.
    pub fn change(env: Env, payee_hash: BytesN<32>) -> Option<Change> {
        store::get(&env, &DataKey::Change(payee_hash))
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
        let payee = linked_address(&env, &line.payee_hash)?;
        Ok(merkle::leaf(
            &env,
            &line,
            &payee,
            &store::config(&env).token,
        ))
    }
}

fn linked_address(env: &Env, payee_hash: &BytesN<32>) -> Result<Address, Error> {
    store::get(env, &DataKey::Payee(payee_hash.clone())).ok_or(Error::NotLinked)
}

fn paid_record(env: &Env, key: &BytesN<32>) -> Paid {
    store::get(env, &DataKey::Paid(key.clone())).unwrap_or(Paid {
        total: 0,
        count: 0,
        last_seq: 0,
        joined: 0,
    })
}

fn next_seq(paid: &Paid) -> Result<u32, Error> {
    paid.last_seq.checked_add(1).ok_or(Error::Overflow)
}

fn has_enough_approvals(batch: &Batch, config: &Config) -> bool {
    batch.total <= config.limit || batch.second.is_some()
}

/// Checks that a line is exactly what was approved. Returns where to pay it.
fn check_line(
    env: &Env,
    config: &Config,
    batch_root: &BytesN<32>,
    line: &Line,
) -> Result<Address, Error> {
    if line.amount <= 0 {
        return Err(Error::BadAmount);
    }
    let no_reference = BytesN::from_array(env, &[0; 32]);
    if line.keys.is_empty() || line.keys.contains(&no_reference) {
        return Err(Error::NoReference);
    }
    if line.keys.len() > MAX_KEYS {
        return Err(Error::TooManyKeys);
    }
    let to = linked_address(env, &line.payee_hash)?;
    let leaf = merkle::leaf(env, line, &to, &config.token);
    if merkle::root(env, leaf, line) != *batch_root {
        return Err(Error::LineNotInBatch);
    }
    store::keep(env, &DataKey::Payee(line.payee_hash.clone()));
    Ok(to)
}

/// Marks every key of a line as paid. Refuses the line if one key was used,
/// unless it has a single key and a second person allowed this exact payment.
fn record_payment(env: &Env, batch: &Batch, line: &Line) -> Result<(), Error> {
    if line.seq != 1 && line.keys.len() != 1 {
        return Err(Error::BadSequence);
    }
    for (i, key) in line.keys.iter().enumerate() {
        if line.keys.first_index_of(&key) != Some(i as u32) {
            return Err(Error::RepeatedKey);
        }
        let mut paid = paid_record(env, &key);
        if line.seq != 0 && line.seq <= paid.last_seq {
            return Err(Error::AlreadyPaid);
        }
        if line.seq != next_seq(&paid)? {
            return Err(Error::BadSequence);
        }
        if paid.count > 0 {
            use_repeat_permission(env, batch, line, &key)?;
        } else {
            paid.joined = line.keys.len();
        }
        paid.total = paid.total.checked_add(line.amount).ok_or(Error::Overflow)?;
        paid.count = paid.count.checked_add(1).ok_or(Error::Overflow)?;
        paid.last_seq = line.seq;
        store::set(env, &DataKey::Paid(key), &paid);
    }
    Ok(())
}

fn use_repeat_permission(
    env: &Env,
    batch: &Batch,
    line: &Line,
    key: &BytesN<32>,
) -> Result<(), Error> {
    let key = DataKey::Repeat(key.clone());
    let repeat: Repeat = store::get(env, &key).ok_or(Error::RepeatNotApproved)?;
    let same_payment = repeat.seq == line.seq
        && repeat.amount == line.amount
        && repeat.payee_hash == line.payee_hash;
    if !same_payment || repeat.approver == batch.first {
        return Err(Error::RepeatNotApproved);
    }
    store::remove(env, &key);
    Ok(())
}

/// Counts a line against the total and number of lines that people approved.
fn add_to_batch(batch: &mut Batch, amount: i128) -> Result<(), Error> {
    batch.paid_total = batch
        .paid_total
        .checked_add(amount)
        .ok_or(Error::Overflow)?;
    batch.paid_count = batch.paid_count.checked_add(1).ok_or(Error::Overflow)?;
    if batch.paid_total > batch.total || batch.paid_count > batch.count {
        return Err(Error::OverBatchTotal);
    }
    if batch.paid_count == batch.count && batch.paid_total != batch.total {
        return Err(Error::BatchMismatch);
    }
    Ok(())
}
