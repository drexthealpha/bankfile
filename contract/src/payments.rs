//! Approving batches, and paying each line once.

use soroban_sdk::{
    contractimpl,
    token::TokenClient,
    xdr::{FromXdr, ToXdr},
    Address, Bytes, BytesN, Env, MuxedAddress, Vec,
};

use crate::{
    approvers, early, merkle, store, suppliers::linked_payee, types::*, BankFile, BankFileArgs,
    BankFileClient, MAX_APPROVAL_TIME, MAX_KEYS,
};

#[contractimpl]
impl BankFile {
    /// Approves a batch.
    // The first call opens it and decides whether one person is enough. A
    // second approver repeats the same numbers. A batch that is expired,
    // cancelled, or approved only by people who left starts from no approvals,
    // and keeps its record of what was paid. The approval that completes it can
    // pay `lines`. Nobody signs for them: as in `pay`, the approvals fix them.
    pub fn approve(
        env: Env,
        batch_root: BytesN<32>,
        total: i128,
        count: u32,
        expires: u64,
        approver: Address,
        lines: Vec<Line>,
    ) -> Result<(), Error> {
        let config = store::config_if_running(&env)?;
        let what = (&batch_root, total, count, expires, &approver);
        approvers::require_for(&config, &approver, what)?;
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
        if old.as_ref().is_some_and(|b| b.cancelled && b.signed_over) {
            return Err(Error::BatchCancelled); // its new owner relies on these approvals
        }
        // Smaller totals would stop a bill that paid somebody.
        if old
            .as_ref()
            .is_some_and(|b| b.signed_over && (b.total, b.count) != (total, count))
        {
            return Err(Error::BatchMismatch);
        }
        let batch = match old {
            Some(open)
                if !open.cancelled
                    && now < open.expires
                    && !approvers::of_batch(&config, &open).is_empty() =>
            {
                let people = approvers::of_batch(&config, &open);
                if people.contains(&approver) {
                    return Err(Error::SamePerson);
                }
                if people.len() > 1 {
                    return Err(Error::AlreadyApproved);
                }
                if (open.total, open.count, open.expires) != (total, count, expires) {
                    return Err(Error::BatchMismatch);
                }
                Batch {
                    first: people.first_unchecked(),
                    second: Some(approver.clone()),
                    ..open
                }
            }
            _ => Batch {
                total,
                count,
                expires,
                first: approver.clone(),
                second: None,
                needs_two: !approvers::count_alone(&env, &config, total),
                paid_total,
                paid_count,
                cancelled: false,
                signed_over: old.is_some_and(|batch| batch.signed_over),
            },
        };
        store::set(&env, &key, &batch);
        BatchApproved {
            batch_root: batch_root.clone(),
            approver,
            total,
            count,
            expires,
            ready: approvers::are_enough(&config, &batch),
        }
        .publish(&env);
        if !lines.is_empty() {
            return pay_lines(&env, &config, batch_root, batch, lines);
        }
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
        approvers::require(&config, &approver)?;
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
    // Anyone may call, so any server can finish the work after a crash: the
    // approvals fix every payment, and the caller only decides when.
    pub fn pay(env: Env, batch_root: BytesN<32>, lines: Vec<Line>) -> Result<(), Error> {
        let config = store::config_if_running(&env)?;
        let key = DataKey::Batch(batch_root.clone());
        let batch = store::get(&env, &key).ok_or(Error::BatchNotFound)?;
        if lines.is_empty() {
            return Err(Error::NoLines);
        }
        pay_lines(&env, &config, batch_root, batch, lines)
    }

    /// Stops the unpaid rest of a batch, except bills that were signed over.
    // Any one approver may do it, also while paused.
    pub fn cancel(env: Env, batch_root: BytesN<32>, approver: Address) -> Result<(), Error> {
        approvers::require(&store::config(&env), &approver)?;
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
}

/// Pays lines of a batch, all of them or none.
pub fn pay_lines(
    env: &Env,
    config: &Config,
    batch_root: BytesN<32>,
    mut batch: Batch,
    lines: Vec<Line>,
) -> Result<(), Error> {
    let now = env.ledger().timestamp();
    // The approvals of a bill that paid somebody stay good.
    let unagreed = |line| early::agreed(env, &batch_root, &line).is_none();
    if lines.iter().any(unagreed) {
        if now >= batch.expires {
            return Err(Error::BatchExpired);
        }
        if !approvers::are_enough(config, &batch) {
            return Err(Error::SecondApprovalNeeded);
        }
    }
    let people = approvers::of_batch(config, &batch);
    for line in lines.iter() {
        let supplier = check_line(env, config, &batch_root, &people, &line)?;
        let passed = early::passed_on(env, &line)?;
        if batch.cancelled && passed.is_none() {
            return Err(Error::BatchCancelled);
        }
        if now < line.due {
            return Err(Error::TooEarly);
        }
        record_payment(env, config, &batch, &line)?;
        add_to_batch(&mut batch, line.amount)?;
        send(env, config, &supplier, passed, line)?;
    }
    store::set(env, &DataKey::Batch(batch_root), &batch);
    store::set_aside(env, &config.token, 0) // no payment took the money of others
}

/// Checks that a line is exactly what was approved, and not only by the person
/// who vouched for its supplier. Returns where to pay it.
pub fn check_line(
    env: &Env,
    config: &Config,
    batch_root: &BytesN<32>,
    people: &Vec<Address>,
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
    let in_batch = |payee: &Address| {
        let leaf = merkle::leaf(env, line, payee, &config.token);
        merkle::root(env, leaf, line) == *batch_root
    };
    if let Some(supplier) = early::agreed(env, batch_root, line) {
        return Some(supplier).filter(in_batch).ok_or(Error::LineNotInBatch);
    }
    let payee = linked_payee(env, &line.payee_hash)?;
    if !in_batch(&payee.address) {
        return Err(Error::LineNotInBatch);
    }
    if !approvers::include_another(people, &payee) {
        return Err(Error::OnlyLinkerApproved);
    }
    Ok(payee.address)
}

/// The supplier's address with the bill's number inside: the start of its keyed
/// hash, which tells others nothing. Written down, an address ends in 32 bytes.
pub fn with_bill(env: &Env, to: &Address, line: &Line) -> Result<MuxedAddress, Error> {
    let plain = to.to_xdr(env);
    let kind = if plain.get(7) == Some(1) { 5 } else { 2 };
    let mut numbered = Bytes::from_array(env, &[0, 0, 0, 18, 0, 0, 0, kind]);
    let bill: Bytes = line.keys.get_unchecked(0).into();
    numbered.append(&bill.slice(..8));
    numbered.append(&plain.slice(plain.len() - 32..));
    MuxedAddress::from_xdr(env, &numbered).map_err(|_| Error::BadAddress)
}

/// Marks every key of a line as paid. Refuses the line if one key was used,
/// unless it has a single key and a second person allowed this exact payment.
pub fn record_payment(env: &Env, config: &Config, batch: &Batch, line: &Line) -> Result<(), Error> {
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
            use_repeat_permission(env, config, batch, line, &key)?;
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

/// Uses up the permission for this exact payment. It must come from an approver
/// other than the batch's first one, so that two people agreed.
pub fn use_repeat_permission(
    env: &Env,
    config: &Config,
    batch: &Batch,
    line: &Line,
    key: &BytesN<32>,
) -> Result<(), Error> {
    let key = DataKey::Repeat(key.clone());
    let repeat: Repeat = store::get(env, &key).ok_or(Error::RepeatNotApproved)?;
    let same_payment = repeat.seq == line.seq
        && repeat.amount == line.amount
        && repeat.payee_hash == line.payee_hash;
    let by_another = approvers::is_approver(config, &repeat.approver)
        && approvers::of_batch(config, batch).first() != Some(repeat.approver);
    if !same_payment || !by_another {
        return Err(Error::RepeatNotApproved);
    }
    store::remove(env, &key);
    Ok(())
}

/// Counts a line against the total and number of lines that people approved.
pub fn add_to_batch(batch: &mut Batch, amount: i128) -> Result<(), Error> {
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

pub fn paid_record(env: &Env, key: &BytesN<32>) -> Paid {
    store::get(env, &DataKey::Paid(key.clone())).unwrap_or(Paid {
        total: 0,
        count: 0,
        last_seq: 0,
        joined: 0,
    })
}

pub fn next_seq(paid: &Paid) -> Result<u32, Error> {
    paid.last_seq.checked_add(1).ok_or(Error::Overflow)
}

/// Moves the money of a line, which is recorded as paid: first the parts that
/// the supplier paid with, in the order it signed them, then the rest to itself.
pub fn send(
    env: &Env,
    config: &Config,
    supplier: &Address,
    passed: Option<PassedOn>,
    line: Line,
) -> Result<(), Error> {
    let transfer = |to: &Address, amount: i128| {
        if amount > 0 {
            let to = with_bill(env, to, &line)?;
            TokenClient::new(env, &config.token).transfer(
                &env.current_contract_address(),
                &to,
                &amount,
            );
        }
        Ok(())
    };
    match passed {
        None => transfer(supplier, line.amount)?,
        Some(passed) => {
            let parts: i128 = passed.parts.iter().map(|part| part.amount).sum();
            if parts > line.amount {
                return Err(Error::NotCovered); // approved again, for less than was promised
            }
            for part in passed.parts.iter() {
                transfer(&part.to, part.amount)?;
            }
            // The supplier may have moved since.
            let now = linked_payee(env, &line.payee_hash)?.address;
            transfer(&now, line.amount - parts)?;
            store::set_aside(env, &config.token, -parts)?;
        }
    }
    Payment {
        payee_hash: line.payee_hash,
        keys: line.keys,
        seq: line.seq,
        amount: line.amount,
    }
    .publish(env);
    Ok(())
}
