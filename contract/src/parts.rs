//! A supplier pays its own suppliers with an approved bill, each with a part,
//! and each of them can pay on with its part. The contract keeps that money.

use soroban_sdk::{contractimpl, token::TokenClient, Address, BytesN, Env, Vec};

use crate::{
    approvers,
    payments::{check_line, paid_record, with_bill},
    store,
    suppliers::linked_payee,
    types::*,
    BankFile, BankFileArgs, BankFileClient, MAX_PAUSE, MOST_PARTS,
};

#[contractimpl]
impl BankFile {
    /// Sets how much money may be set aside for parts of this supplier's bills.
    /// Nothing may be before two approvers name the same amount. The result is
    /// true when the amount is in use.
    // For each supplier apart, so that one of them never uses up what the
    // company keeps for another. One approver is enough to lower it. What is
    // set aside already stays.
    pub fn allow_set_aside(
        env: Env,
        payee_hash: BytesN<32>,
        most: i128,
        approver: Address,
    ) -> Result<bool, Error> {
        let config = store::config(&env);
        approvers::require(&config, &approver)?;
        if most < 0 {
            return Err(Error::BadAmount);
        }
        let ask = DataKey::AsideVote(payee_hash.clone());
        let mut aside = store::aside_of(&env, &payee_hash);
        let vote: Option<(i128, Address)> = store::get(&env, &ask);
        let first = vote.filter(|(same, _)| *same == most).map(|(_, who)| who);
        let lower = most <= aside.most;
        if !lower && !approvers::is_second(&config, &first, &approver)? {
            store::set(&env, &ask, &(most, approver));
            return Ok(false);
        }
        store::remove(&env, &ask);
        aside.most = most;
        store::set(&env, &DataKey::AsideOf(payee_hash.clone()), &aside);
        AsideAllowed {
            payee_hash,
            most,
            approver,
        }
        .publish(&env);
        Ok(true)
    }

    /// The supplier pays `to`, such as its own supplier, with `amount` of an
    /// approved, unpaid bill. The contract sets that money aside for `to`. The
    /// supplier signs. Returns the supplier's address.
    // Again with what is left, until all of it is used. So nobody can pay with
    // the same money twice. Refused when the contract does not hold the money,
    // or when the company does not allow so much for this supplier.
    pub fn assign(
        env: Env,
        batch_root: BytesN<32>,
        line: Line,
        to: Address,
        amount: i128,
    ) -> Result<Address, Error> {
        give_part(&env, batch_root, line, to, amount, false)
    }

    /// Like `assign`. But when the contract does not hold the money yet, the
    /// parts of the bill wait for it: see `lock`.
    // It has its own name, so that nobody takes a part that waits for money
    // that is there.
    pub fn assign_waiting(
        env: Env,
        batch_root: BytesN<32>,
        line: Line,
        to: Address,
        amount: i128,
    ) -> Result<Address, Error> {
        give_part(&env, batch_root, line, to, amount, true)
    }

    /// Sets the money aside for the parts of a bill that wait for it. Anyone
    /// may call, such as right after a customer paid the company.
    // Until then nothing is promised: a cancel stops the whole bill, and the
    // parts do not come back when the bill is approved again.
    pub fn lock(env: Env, batch_root: BytesN<32>, line: Line) -> Result<(), Error> {
        let config = store::config(&env);
        let (_, passed) = owed(&env, &batch_root, &line).ok_or(Error::NothingToAssign)?;
        let waiting = passed.filter(|passed| !passed.locked);
        let mut passed = waiting.ok_or(Error::NothingToAssign)?;
        let amount = passed.used();
        passed.lock(&env, &config, amount)?;
        save(&env, &line.keys, &passed);
        let keys = line.keys;
        Locked { keys, amount }.publish(&env);
        Ok(())
    }

    /// Whoever got a part of a bill pays `to` with `amount` of it, at full
    /// value. `from` signs. `keys` are all invoices of the bill.
    // The company agreed already, so this needs nobody of it. A part that waits
    // for its money moves too, and still waits.
    pub fn pass_on(
        env: Env,
        keys: Vec<BytesN<32>>,
        from: Address,
        to: Address,
        amount: i128,
    ) -> Result<(), Error> {
        let config = store::config(&env);
        not_here(&env, &to)?;
        let mut passed = of_bill(&env, &keys, None)?.ok_or(Error::NothingToAssign)?;
        may_move(&env, &config, &passed)?;
        if !passed.locked && !may_wait(&env, &keys, &passed) {
            return Err(Error::NothingToAssign);
        }
        from.require_auth();
        let has = passed.take(&from).ok_or(Error::NothingToAssign)?;
        if amount <= 0 || amount > has {
            return Err(Error::BadAmount);
        }
        if from == to {
            return Err(Error::BadAddress);
        }
        accepts(&env, &config, &to);
        if amount < has {
            passed.give(&from, has - amount)?;
        }
        passed.give(&to, amount)?;
        save(&env, &keys, &passed);
        Assigned {
            to,
            keys,
            amount,
            locked: passed.locked,
        }
        .publish(&env);
        Ok(())
    }

    /// Pays `to` its part of a bill from the bill's day on, also when nothing
    /// else of the bill can be paid, such as after a cancel. Anyone may call.
    // A pause delays it until 7 days after that day at most.
    pub fn pay_part(env: Env, keys: Vec<BytesN<32>>, to: Address) -> Result<(), Error> {
        let config = store::config(&env);
        let mut passed = of_bill(&env, &keys, None)?.ok_or(Error::NothingToAssign)?;
        may_move(&env, &config, &passed)?;
        if !passed.locked {
            return Err(Error::NotCovered); // `pay` pays it with the whole bill
        }
        if env.ledger().timestamp() < passed.due {
            return Err(Error::TooEarly);
        }
        let amount = passed.take(&to).ok_or(Error::NothingToAssign)?;
        passed.sent += amount;
        save(&env, &keys, &passed);
        store::add_aside(&env, &passed.payee_hash, -amount)?;
        TokenClient::new(&env, &config.token).transfer(
            &env.current_contract_address(),
            with_bill(&env, &to, &keys.get_unchecked(0))?,
            &amount,
        );
        PartPaid { to, keys, amount }.publish(&env);
        Ok(())
    }
}

fn give_part(
    env: &Env,
    batch_root: BytesN<32>,
    line: Line,
    to: Address,
    amount: i128,
    waits: bool,
) -> Result<Address, Error> {
    let config = store::config(env);
    not_here(env, &to)?;
    let (supplier, passed) = owed(env, &batch_root, &line).ok_or(Error::NothingToAssign)?;
    supplier.require_auth();
    let mut passed = passed.unwrap_or(PassedOn {
        round: round(env, &batch_root),
        batch_root,
        payee_hash: line.payee_hash.clone(),
        from: supplier.clone(),
        joined: line.keys.len(),
        due: line.due,
        least: (line.amount + MOST_PARTS - 1) / MOST_PARTS,
        locked: false,
        sent: 0,
        parts: Vec::new(env),
    });
    let left = line.amount - passed.used();
    if left == 0 {
        return Err(Error::NothingToAssign);
    }
    if amount <= 0 || amount > left {
        return Err(Error::BadAmount);
    }
    accepts(env, &config, &to);
    passed.give(&to, amount)?;
    let more = if passed.locked { amount } else { passed.used() };
    match passed.lock(env, &config, more) {
        Err(Error::NotCovered) if waits && !passed.locked => {}
        done => done?,
    }
    save(env, &line.keys, &passed);
    Assigned {
        to,
        keys: line.keys,
        amount,
        locked: passed.locked,
    }
    .publish(env);
    Ok(supplier)
}

impl PassedOn {
    /// What the supplier paid with already.
    pub fn used(&self) -> i128 {
        self.sent + self.parts.iter().map(|part| part.amount).sum::<i128>()
    }

    /// Sets `more` aside for the parts, if the company holds and allows it.
    fn lock(&mut self, env: &Env, config: &Config, more: i128) -> Result<(), Error> {
        let aside = store::aside_of(env, &self.payee_hash);
        if more > aside.most - aside.now {
            return Err(Error::OverAsideLimit);
        }
        store::cover(env, &config.token, more)?;
        store::add_aside(env, &self.payee_hash, more)?;
        self.locked = true;
        let key = DataKey::Batch(self.batch_root.clone());
        let mut batch: Batch = store::get(env, &key).ok_or(Error::BatchNotFound)?;
        batch.signed_over = true;
        store::set(env, &key, &batch);
        Ok(())
    }

    /// Everybody has one part at most, and none is too small. Otherwise one who
    /// has a part could cut it into so many that nobody else gets one.
    fn give(&mut self, to: &Address, amount: i128) -> Result<(), Error> {
        let amount = amount + self.take(to).unwrap_or(0);
        if amount < self.least {
            return Err(Error::PartTooSmall);
        }
        let to = to.clone();
        self.parts.push_back(Part { to, amount });
        Ok(())
    }

    fn take(&mut self, who: &Address) -> Option<i128> {
        let at = self.parts.iter().position(|part| part.to == *who)? as u32;
        let part = self.parts.get(at)?;
        self.parts.remove(at);
        Some(part.amount)
    }
}

fn save(env: &Env, keys: &Vec<BytesN<32>>, passed: &PassedOn) {
    for key in keys.iter() {
        store::set(env, &DataKey::Assigned(key), passed);
    }
}

fn not_here(env: &Env, to: &Address) -> Result<(), Error> {
    if *to == env.current_contract_address() {
        return Err(Error::BadAddress); // the company would pay itself
    }
    Ok(())
}

/// Stops the call for a wallet that does not accept the money: its token says so.
fn accepts(env: &Env, config: &Config, to: &Address) {
    TokenClient::new(env, &config.token).balance(to);
}

/// A pause stops a part until 7 days after its day, and no longer.
fn may_move(env: &Env, config: &Config, passed: &PassedOn) -> Result<(), Error> {
    let over = env.ledger().timestamp() >= passed.due.saturating_add(MAX_PAUSE);
    if config.paused && !over {
        return Err(Error::Paused);
    }
    Ok(())
}

/// Whether the bill of parts that wait for their money can still be paid.
fn may_wait(env: &Env, keys: &Vec<BytesN<32>>, passed: &PassedOn) -> bool {
    let batch = store::get::<Batch>(env, &DataKey::Batch(passed.batch_root.clone()));
    batch.is_some_and(|b| !b.cancelled && env.ledger().timestamp() < b.expires)
        && keys.iter().all(|key| paid_record(env, &key).count == 0)
}

/// Sends every part of a bill that is being paid. A part whose wallet refuses
/// the money now stays set aside, and stops nobody else: see `pay_part`.
pub fn send_parts(
    env: &Env,
    config: &Config,
    batch_root: &BytesN<32>,
    line: &Line,
) -> Result<i128, Error> {
    let Some(mut passed) = passed_on(env, batch_root, line)? else {
        return Ok(line.amount);
    };
    let used = passed.used();
    if !passed.locked {
        store::add_aside(env, &line.payee_hash, used)?; // for whoever does not take it now
        passed.locked = true;
    }
    let here = env.current_contract_address();
    let token = TokenClient::new(env, &config.token);
    let mut refused = Vec::new(env);
    let before = passed.sent;
    for part in passed.parts.iter() {
        let to = with_bill(env, &part.to, &line.keys.get_unchecked(0))?;
        match token.try_transfer(&here, to, &part.amount) {
            Ok(Ok(())) => passed.sent += part.amount,
            _ => refused.push_back(part),
        }
    }
    passed.parts = refused;
    save(env, &line.keys, &passed);
    store::add_aside(env, &line.payee_hash, before - passed.sent)?;
    Ok(line.amount - used)
}

/// Who is owed what is left of an approved, unpaid bill, and the parts that the
/// supplier paid with already.
pub fn owed(
    env: &Env,
    batch_root: &BytesN<32>,
    line: &Line,
) -> Option<(Address, Option<PassedOn>)> {
    let config = store::config_if_running(env).ok()?;
    let batch: Batch = store::get(env, &DataKey::Batch(batch_root.clone()))?;
    let unpaid = |key: BytesN<32>| paid_record(env, &key).count == 0;
    if batch.cancelled || line.seq != 1 || !line.keys.iter().all(unpaid) {
        return None;
    }
    let passed = passed_on(env, batch_root, line).ok()?;
    let people = approvers::of_batch(&config, &batch);
    let supplier = check_line(env, &config, batch_root, &people, line).ok()?;
    if !passed.as_ref().is_some_and(|passed| passed.locked) {
        let good =
            env.ledger().timestamp() < batch.expires && approvers::are_enough(&config, &batch);
        return good.then_some((supplier, passed));
    }
    let here = agreed(env, batch_root, line).is_some();
    let now = linked_payee(env, &line.payee_hash).ok()?.address;
    here.then_some((now, passed))
}

/// The parts of a bill that its supplier paid with, if any.
pub fn passed_on(
    env: &Env,
    batch_root: &BytesN<32>,
    line: &Line,
) -> Result<Option<PassedOn>, Error> {
    if line.seq != 1 {
        return Ok(None); // a second payment is not passed on
    }
    of_bill(env, &line.keys, Some(batch_root))
}

/// How often the approvals of a batch started again.
pub fn round(env: &Env, batch_root: &BytesN<32>) -> u32 {
    let batch: Option<Batch> = store::get(env, &DataKey::Batch(batch_root.clone()));
    batch.map_or(0, |batch| batch.round)
}

/// The parts of a bill, as stored under one of its invoices. Those that wait
/// for their money ended if the bill was approved again since.
pub fn of_key(env: &Env, key: BytesN<32>) -> Option<PassedOn> {
    store::get::<PassedOn>(env, &DataKey::Assigned(key))
        .filter(|p| p.locked || p.round == round(env, &p.batch_root))
}

/// `batch_root`: parts that wait for their money count in their own batch only.
fn of_bill(
    env: &Env,
    keys: &Vec<BytesN<32>>,
    batch_root: Option<&BytesN<32>>,
) -> Result<Option<PassedOn>, Error> {
    let counts = |p: &PassedOn| p.locked || batch_root.is_none_or(|root| p.batch_root == *root);
    let of = |key| of_key(env, key).filter(counts);
    let first = of(keys.first().ok_or(Error::NoReference)?);
    let other_invoices = first.iter().any(|p| p.joined != keys.len());
    if other_invoices || keys.iter().any(|key| of(key) != first) {
        return Err(Error::AssignedApart);
    }
    Ok(first)
}

/// Where the supplier was paid when it paid with this line, if money is locked
/// for that in this batch. The approvals of that moment then stay good for the
/// line, until somebody cancels.
pub fn agreed(env: &Env, batch_root: &BytesN<32>, line: &Line) -> Option<Address> {
    let passed: PassedOn = store::get(env, &DataKey::Assigned(line.keys.first()?))?;
    let batch: Batch = store::get(env, &DataKey::Batch(batch_root.clone()))?;
    let here = passed.locked && passed.batch_root == *batch_root && batch.signed_over;
    (line.seq == 1 && here).then_some(passed.from)
}
