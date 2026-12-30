//! An approved bill before its day. The company pays it now, for what the supplier offers.
//! Or the supplier pays its own suppliers with it, each with a part.

use soroban_sdk::{contractimpl, token::TokenClient, Address, BytesN, Env, IntoVal, Vec};

use crate::{
    approvers,
    payments::{add_to_batch, check_line, paid_record, record_payment, send},
    store,
    suppliers::linked_payee,
    types::*,
    BankFile, BankFileArgs, BankFileClient, MAX_PARTS,
};

#[contractimpl]
impl BankFile {
    /// Where this line of an approved batch will be paid. Nothing when it is
    /// paid, cancelled, expired, not approved or partly passed on.
    // For other contracts. An approver can still cancel after the answer.
    pub fn will_pay(env: Env, batch_root: BytesN<32>, line: Line) -> Option<Address> {
        match owed(&env, &batch_root, &line)? {
            (supplier, None) => Some(supplier),
            _ => None,
        }
    }

    /// The supplier pays `to`, such as its own supplier, with `amount` of an
    /// approved, unpaid bill. The contract sets that money aside for `to`, and
    /// whoever pays the bill pays that part to `to`. The supplier signs.
    /// Returns the supplier's address.
    // Again with what is left, until all of it is used. So nobody can pay with
    // the same money twice. Refused when the contract does not hold the money.
    pub fn assign(
        env: Env,
        batch_root: BytesN<32>,
        line: Line,
        to: Address,
        amount: i128,
    ) -> Result<Address, Error> {
        if to == env.current_contract_address() {
            return Err(Error::BadAddress); // the company would pay itself
        }
        let (supplier, passed) = owed(&env, &batch_root, &line).ok_or(Error::NothingToAssign)?;
        supplier.require_auth();
        let mut passed = passed.unwrap_or(PassedOn {
            batch_root: batch_root.clone(),
            from: supplier.clone(),
            joined: line.keys.len(),
            parts: Vec::new(&env),
        });
        let used: i128 = passed.parts.iter().map(|part| part.amount).sum();
        if used == line.amount || passed.parts.len() == MAX_PARTS {
            return Err(Error::NothingToAssign);
        }
        if amount <= 0 || amount > line.amount - used {
            return Err(Error::BadAmount);
        }
        // Refused for a wallet that does not accept the money: it would stop the whole bill.
        let token = store::config(&env).token;
        TokenClient::new(&env, &token).balance(&to);
        store::set_aside(&env, &token, amount)?;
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
        passed.parts.push_back(Part {
            to: to.clone(),
            amount,
        });
        for key in line.keys.iter() {
            store::set(&env, &DataKey::Assigned(key), &passed);
        }
        let keys = line.keys;
        Assigned { to, keys, amount }.publish(&env);
        Ok(supplier)
    }

    /// The supplier takes `amount`, at most the whole bill, if an approved bill
    /// is paid now and not on its day.
    // The supplier's own offer, to the company alone: nobody else gets a part.
    // A new offer replaces the old one.
    pub fn offer(env: Env, batch_root: BytesN<32>, line: Line, amount: i128) -> Result<(), Error> {
        let supplier = Self::will_pay(env.clone(), batch_root, line.clone());
        let supplier = supplier.ok_or(Error::NothingToAssign)?;
        let key = line.keys.get_unchecked(0);
        supplier.require_auth_for_args((&key, amount).into_val(&env));
        if amount <= 0 || amount > line.amount {
            return Err(Error::BadAmount);
        }
        store::set(&env, &DataKey::Offer(key.clone()), &amount);
        Offered { key, amount }.publish(&env);
        Ok(())
    }

    /// Pays a bill now for what its supplier offered. The bill is then paid.
    // One approver is enough: all of it was approved already, for this supplier.
    pub fn pay_early(
        env: Env,
        batch_root: BytesN<32>,
        line: Line,
        amount: i128,
        approver: Address,
    ) -> Result<(), Error> {
        let config = store::config_if_running(&env)?;
        let key = line.keys.get_unchecked(0);
        approvers::require_for(&config, &approver, (&key, amount, &approver))?;
        let offer = DataKey::Offer(key);
        if store::get(&env, &offer) != Some(amount) {
            return Err(Error::NoOffer);
        }
        let supplier = Self::will_pay(env.clone(), batch_root.clone(), line.clone());
        let supplier = supplier.ok_or(Error::NothingToAssign)?;
        store::remove(&env, &offer);
        let root = DataKey::Batch(batch_root);
        let mut batch: Batch = store::get(&env, &root).ok_or(Error::BatchNotFound)?;
        add_to_batch(&mut batch, line.amount)?;
        store::set(&env, &root, &batch);
        let less = Line { amount, ..line };
        record_payment(&env, &config, &batch, &less)?;
        send(&env, &config, &supplier, None, less)?;
        store::set_aside(&env, &config.token, 0)
    }
}

/// Who is owed what is left of an approved, unpaid bill, and the parts that the
/// supplier paid with already. Those were agreed, so nothing later stops them.
fn owed(env: &Env, batch_root: &BytesN<32>, line: &Line) -> Option<(Address, Option<PassedOn>)> {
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
    let of = |key| store::get::<PassedOn>(env, &DataKey::Assigned(key));
    let first = of(line.keys.get_unchecked(0));
    let other_invoices = first.iter().any(|p| p.joined != line.keys.len());
    if other_invoices || line.keys.iter().any(|key| of(key) != first) {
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
