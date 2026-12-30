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
    /// Sets how much money may be set aside for parts of bills, all together.
    /// Nothing may be before two approvers name the same amount. The result is
    /// true when the amount is in use.
    // One approver is enough to lower it. What is set aside already stays.
    pub fn allow_set_aside(env: Env, most: i128, approver: Address) -> Result<bool, Error> {
        let mut config = store::config(&env);
        approvers::require(&config, &approver)?;
        if most < 0 {
            return Err(Error::BadAmount);
        }
        let votes = env.storage().instance();
        let vote: Option<(i128, Address)> = votes.get(&DataKey::AsideVote);
        let first = vote.filter(|(same, _)| *same == most).map(|(_, who)| who);
        let lower = most <= config.most_aside;
        if !lower && !approvers::is_second(&config, &first, &approver)? {
            votes.set(&DataKey::AsideVote, &(most, approver));
            return Ok(false);
        }
        votes.remove(&DataKey::AsideVote);
        config.most_aside = most;
        store::save_config(&env, &config);
        AsideAllowed { most, approver }.publish(&env);
        Ok(true)
    }

    /// The supplier pays `to`, such as its own supplier, with `amount` of an
    /// approved, unpaid bill. The contract sets that money aside for `to`. The
    /// supplier signs. Returns the supplier's address.
    // Again with what is left, until all of it is used. So nobody can pay with
    // the same money twice. Refused when the contract does not hold the money,
    // or when the company does not allow so much to be set aside.
    pub fn assign(
        env: Env,
        batch_root: BytesN<32>,
        line: Line,
        to: Address,
        amount: i128,
    ) -> Result<Address, Error> {
        let config = store::config(&env);
        not_here(&env, &to)?;
        let (supplier, passed) = owed(&env, &batch_root, &line).ok_or(Error::NothingToAssign)?;
        supplier.require_auth();
        let mut passed = passed.unwrap_or(PassedOn {
            batch_root: batch_root.clone(),
            from: supplier.clone(),
            joined: line.keys.len(),
            due: line.due,
            least: (line.amount + MOST_PARTS - 1) / MOST_PARTS,
            sent: 0,
            parts: Vec::new(&env),
        });
        let left = line.amount - passed.used();
        if left == 0 {
            return Err(Error::NothingToAssign);
        }
        if amount <= 0 || amount > left {
            return Err(Error::BadAmount);
        }
        accepts(&env, &config, &to);
        passed.give(&to, amount)?;
        store::cover(&env, &config.token, amount)?;
        if store::add_aside(&env, amount)? > config.most_aside {
            return Err(Error::OverAsideLimit);
        }
        let batch = DataKey::Batch(batch_root);
        let open: Batch = store::get(&env, &batch).ok_or(Error::BatchNotFound)?;
        let signed_over = true;
        store::set(
            &env,
            &batch,
            &Batch {
                signed_over,
                ..open
            },
        );
        save(&env, &line.keys, &passed);
        let keys = line.keys;
        Assigned { to, keys, amount }.publish(&env);
        Ok(supplier)
    }

    /// Whoever got a part of a bill pays `to` with `amount` of it, at full
    /// value. `from` signs. `keys` are all invoices of the bill.
    // The money is set aside already, so this needs nobody of the company.
    pub fn pass_on(
        env: Env,
        keys: Vec<BytesN<32>>,
        from: Address,
        to: Address,
        amount: i128,
    ) -> Result<(), Error> {
        let config = store::config(&env);
        not_here(&env, &to)?;
        let mut passed = of_bill(&env, &keys)?.ok_or(Error::NothingToAssign)?;
        may_move(&env, &config, &passed)?;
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
        Assigned { to, keys, amount }.publish(&env);
        Ok(())
    }

    /// Pays `to` its part of a bill from the bill's day on, also when nothing
    /// else of the bill can be paid. Anyone may call.
    // A pause delays it until 7 days after that day at most.
    pub fn pay_part(env: Env, keys: Vec<BytesN<32>>, to: Address) -> Result<(), Error> {
        let config = store::config(&env);
        let mut passed = of_bill(&env, &keys)?.ok_or(Error::NothingToAssign)?;
        may_move(&env, &config, &passed)?;
        if env.ledger().timestamp() < passed.due {
            return Err(Error::TooEarly);
        }
        let amount = passed.take(&to).ok_or(Error::NothingToAssign)?;
        passed.sent += amount;
        save(&env, &keys, &passed);
        store::add_aside(&env, -amount)?;
        TokenClient::new(&env, &config.token).transfer(
            &env.current_contract_address(),
            with_bill(&env, &to, &keys.get_unchecked(0))?,
            &amount,
        );
        PartPaid { to, keys, amount }.publish(&env);
        Ok(())
    }
}

impl PassedOn {
    /// What the supplier paid with already.
    pub fn used(&self) -> i128 {
        self.sent + self.parts.iter().map(|part| part.amount).sum::<i128>()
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

/// Sends every part of a bill that is being paid. A part whose wallet refuses
/// the money now stays set aside, and stops nobody else: see `pay_part`.
pub fn send_parts(env: &Env, config: &Config, line: &Line) -> Result<i128, Error> {
    let Some(mut passed) = passed_on(env, line)? else {
        return Ok(line.amount);
    };
    let used = passed.used();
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
    store::add_aside(env, before - passed.sent)?;
    Ok(line.amount - used)
}

/// Who is owed what is left of an approved, unpaid bill, and the parts that the
/// supplier paid with already. Those were agreed, so nothing later stops them.
pub fn owed(
    env: &Env,
    batch_root: &BytesN<32>,
    line: &Line,
) -> Option<(Address, Option<PassedOn>)> {
    let config = store::config_if_running(env).ok()?;
    let batch: Batch = store::get(env, &DataKey::Batch(batch_root.clone()))?;
    let unpaid = |key: BytesN<32>| paid_record(env, &key).count == 0;
    if line.seq != 1 || !line.keys.iter().all(unpaid) {
        return None;
    }
    let passed = passed_on(env, line).ok()?;
    let people = approvers::of_batch(&config, &batch);
    let supplier = check_line(env, &config, batch_root, &people, line).ok()?;
    if passed.is_none() {
        let good = !batch.cancelled
            && env.ledger().timestamp() < batch.expires
            && approvers::are_enough(&config, &batch);
        return good.then_some((supplier, None));
    }
    let here = agreed(env, batch_root, line).is_some();
    let now = linked_payee(env, &line.payee_hash).ok()?.address;
    here.then_some((now, passed))
}

/// The parts of a bill that its supplier paid with, if any.
pub fn passed_on(env: &Env, line: &Line) -> Result<Option<PassedOn>, Error> {
    if line.seq != 1 {
        return Ok(None); // a second payment is not passed on
    }
    of_bill(env, &line.keys)
}

fn of_bill(env: &Env, keys: &Vec<BytesN<32>>) -> Result<Option<PassedOn>, Error> {
    let of = |key| store::get::<PassedOn>(env, &DataKey::Assigned(key));
    let first = of(keys.first().ok_or(Error::NoReference)?);
    let other_invoices = first.iter().any(|p| p.joined != keys.len());
    if other_invoices || keys.iter().any(|key| of(key) != first) {
        return Err(Error::AssignedApart);
    }
    Ok(first)
}

/// Where the supplier was paid when it paid with this line, if that was done in
/// this batch. The approvals of that moment then stay good for the line.
pub fn agreed(env: &Env, batch_root: &BytesN<32>, line: &Line) -> Option<Address> {
    let passed: PassedOn = store::get(env, &DataKey::Assigned(line.keys.first()?))?;
    (line.seq == 1 && passed.batch_root == *batch_root).then_some(passed.from)
}
