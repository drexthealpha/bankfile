//! An approved bill before its day. The company pays it now, for what the supplier offers.

use soroban_sdk::{contractimpl, Address, BytesN, Env, IntoVal};

use crate::{
    approvers,
    parts::{owed, round},
    payments::{add_to_batch, record_payment, send},
    store,
    types::*,
    BankFile, BankFileArgs, BankFileClient,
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

    /// The supplier takes `amount`, at most the whole bill, if an approved bill
    /// is paid now and not on its day.
    // The supplier's own offer, to the company alone: nobody else gets a part.
    // A new offer replaces the old one, and it counts for this approval alone:
    // approved again, after a cancel or an expiry, the bill needs a new offer.
    pub fn offer(env: Env, batch_root: BytesN<32>, line: Line, amount: i128) -> Result<(), Error> {
        let supplier = Self::will_pay(env.clone(), batch_root.clone(), line.clone());
        let supplier = supplier.ok_or(Error::NothingToAssign)?;
        let key = line.keys.get_unchecked(0);
        supplier.require_auth_for_args((&key, amount).into_val(&env));
        if amount <= 0 || amount > line.amount {
            return Err(Error::BadAmount);
        }
        let what = (batch_root.clone(), round(&env, &batch_root), amount);
        store::set(&env, &DataKey::Offer(key.clone()), &what);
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
        let what = (batch_root.clone(), round(&env, &batch_root), amount);
        if store::get(&env, &offer) != Some(what) {
            return Err(Error::NoOffer);
        }
        if Self::will_pay(env.clone(), batch_root.clone(), line.clone()).is_none() {
            return Err(Error::NothingToAssign);
        }
        store::remove(&env, &offer);
        let root = DataKey::Batch(batch_root.clone());
        let mut batch: Batch = store::get(&env, &root).ok_or(Error::BatchNotFound)?;
        add_to_batch(&mut batch, line.amount)?;
        store::set(&env, &root, &batch);
        let less = Line { amount, ..line };
        record_payment(&env, &config, &batch, &less)?;
        store::cover(&env, &config.token, amount)?;
        send(&env, &config, &batch_root, less)
    }
}
