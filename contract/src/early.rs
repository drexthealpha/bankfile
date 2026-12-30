//! An approved bill before its day. The company pays it now, for what the supplier offers.
//! Or the supplier passes it on, once, to pay somebody with it.

use soroban_sdk::{contractimpl, Address, BytesN, Env, IntoVal};

use crate::{
    approvers,
    payments::{add_to_batch, check_line, paid_record, record_payment, send},
    store,
    types::*,
    BankFile, BankFileArgs, BankFileClient,
};

#[contractimpl]
impl BankFile {
    /// Where this line of an approved batch will be paid. Nothing when it is
    /// paid, cancelled, expired, not approved or signed over.
    // For other contracts. An approver can still cancel after the answer.
    pub fn will_pay(env: Env, batch_root: BytesN<32>, line: Line) -> Option<Address> {
        let config = store::config_if_running(&env).ok()?;
        let batch: Batch = store::get(&env, &DataKey::Batch(batch_root.clone()))?;
        let open = !batch.cancelled && env.ledger().timestamp() < batch.expires;
        let new = |key: BytesN<32>| {
            line.seq == 1
                && paid_record(&env, &key).count == 0
                && store::get::<PassedOn>(&env, &DataKey::Assigned(key)).is_none()
        };
        if !open || !approvers::are_enough(&config, &batch) || !line.keys.iter().all(new) {
            return None;
        }
        let people = approvers::of_batch(&config, &batch);
        check_line(&env, &config, &batch_root, &people, &line).ok()
    }

    /// Passes an approved, unpaid bill on to `to`, such as the supplier's own
    /// supplier: whoever pays it pays `to`. The supplier signs. Returns the supplier's address.
    // Once for each invoice, so nobody can pay with it twice.
    pub fn assign(
        env: Env,
        batch_root: BytesN<32>,
        line: Line,
        to: Address,
    ) -> Result<Address, Error> {
        if to == env.current_contract_address() {
            return Err(Error::BadAddress); // the company would pay itself
        }
        let supplier = Self::will_pay(env.clone(), batch_root.clone(), line.clone());
        let supplier = supplier.ok_or(Error::NothingToAssign)?;
        supplier.require_auth();
        let batch = DataKey::Batch(batch_root.clone());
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
        let passed = PassedOn {
            to: to.clone(),
            batch_root,
            from: supplier.clone(),
        };
        for key in line.keys.iter() {
            store::set(&env, &DataKey::Assigned(key), &passed);
        }
        let keys = line.keys;
        Assigned { to, keys }.publish(&env);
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
        send(&env, &config, &supplier, less)
    }
}

/// Who a line's invoices were signed over to: all to one address, or none.
pub fn assigned(env: &Env, line: &Line) -> Result<Option<Address>, Error> {
    if line.seq != 1 {
        return Ok(None); // a second payment is not passed on
    }
    let to = |key| store::get::<PassedOn>(env, &DataKey::Assigned(key)).map(|passed| passed.to);
    let first = to(line.keys.get_unchecked(0));
    if line.keys.iter().any(|key| to(key) != first) {
        return Err(Error::AssignedApart);
    }
    Ok(first)
}

/// Where the supplier was paid when it passed this line on, if that was done in
/// this batch. The approvals of that moment then stay good for the line.
pub fn agreed(env: &Env, batch_root: &BytesN<32>, line: &Line) -> Option<Address> {
    let key = DataKey::Assigned(line.keys.first()?);
    let passed: PassedOn = store::get(env, &key)?;
    (line.seq == 1 && passed.batch_root == *batch_root).then_some(passed.from)
}
