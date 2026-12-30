//! Approving batches, and paying each line once.

use soroban_sdk::{
    contractimpl,
    token::TokenClient,
    xdr::{FromXdr, ToXdr},
    Address, Bytes, BytesN, Env, MuxedAddress, Vec,
};

use crate::{
    approvers, merkle, parts, store, suppliers::linked_payee, types::*, BankFile, BankFileArgs,
    BankFileClient, MAX_APPROVAL_TIME, MAX_KEYS,
};

#[contractimpl]
impl BankFile {
    /// Approves a batch.
    // The first call opens it and decides whether one person is enough. A
    // second approver repeats the same numbers. A batch that is expired,
    // cancelled, or approved only by people who left starts from no approvals,
    // and keeps its record of what was paid. What suppliers offered for its
    // bills, or paid with money that was not there yet, ended. The approval that completes it can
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
        // Smaller totals would stop a bill that paid somebody.
        let round = old.as_ref().map_or(0, |batch| batch.round + 1);
        let signed_over = old.as_ref().is_some_and(|b| b.signed_over && !b.cancelled);
        let same = |b: &Batch| (b.total, b.count) == (total, count);
        if signed_over && !old.as_ref().is_some_and(same) {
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
                signed_over,
                round,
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

    /// Stops everything of a batch that is unpaid. Only money that is locked
    /// for others already still goes to them: see `pay_part`. Offers and parts
    /// that wait for their money end, also when the bill is approved again.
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
    if batch.cancelled {
        return Err(Error::BatchCancelled);
    }
    let now = env.ledger().timestamp();
    // The approvals of a bill that paid somebody stay good.
    let unagreed = |line| parts::agreed(env, &batch_root, &line).is_none();
    if lines.iter().any(unagreed) {
        if now >= batch.expires {
            return Err(Error::BatchExpired);
        }
        if !approvers::are_enough(config, &batch) {
            return Err(Error::SecondApprovalNeeded);
        }
    }
    let people = approvers::of_batch(config, &batch);
    let mut rest = 0i128;
    for line in lines.iter() {
        check_line(env, config, &batch_root, &people, &line)?;
        let passed = parts::passed_on(env, &batch_root, &line)?;
        if now < line.due {
            return Err(Error::TooEarly);
        }
        let locked = passed.filter(|passed| passed.locked);
        let used = locked.map_or(0, |passed| passed.used());
        if used > line.amount {
            return Err(Error::BadAmount); // approved again, for less than was promised
        }
        record_payment(env, config, &batch, &line)?;
        add_to_batch(&mut batch, line.amount)?;
        rest += line.amount - used; // within the total of the batch
    }
    store::set(env, &DataKey::Batch(batch_root.clone()), &batch);
    store::cover(env, &config.token, rest)?;
    for line in lines.iter() {
        send(env, config, &batch_root, line)?;
    }
    Ok(())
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
    if let Some(supplier) = parts::agreed(env, batch_root, line) {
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
pub fn with_bill(env: &Env, to: &Address, key: &BytesN<32>) -> Result<MuxedAddress, Error> {
    let plain = to.to_xdr(env);
    let kind = if plain.get(7) == Some(1) { 5 } else { 2 };
    let mut numbered = Bytes::from_array(env, &[0, 0, 0, 18, 0, 0, 0, kind]);
    let bill: Bytes = key.clone().into();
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
/// the supplier paid with, then the rest to where the supplier is paid now.
pub fn send(env: &Env, config: &Config, batch_root: &BytesN<32>, line: Line) -> Result<(), Error> {
    let rest = parts::send_parts(env, config, batch_root, &line)?;
    if rest > 0 {
        let supplier = linked_payee(env, &line.payee_hash)?.address;
        TokenClient::new(env, &config.token).transfer(
            &env.current_contract_address(),
            with_bill(env, &supplier, &line.keys.get_unchecked(0))?,
            &rest,
        );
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
