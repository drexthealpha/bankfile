//! Where each supplier is paid: only who has the private link says it, and a change waits.

use soroban_sdk::{contractimpl, xdr::ToXdr, Address, BytesN, Env};

use crate::{
    approvers, require_wait_over, store, types::*, BankFile, BankFileArgs, BankFileClient,
};

#[contractimpl]
impl BankFile {
    /// Says who ordered from a supplier, and which code went to the contact of
    /// that order. Without it nobody can say where the supplier is paid.
    // A new code replaces the old one, so a link that went astray is worthless.
    pub fn vouch(
        env: Env,
        payee_hash: BytesN<32>,
        code: BytesN<32>,
        by: Address,
    ) -> Result<(), Error> {
        let config = store::config_if_running(&env)?;
        let person = approvers::person(&config, &by).ok_or(Error::NotApprover)?;
        person.address.require_auth();
        if person.may_approve() {
            person.page.require_auth();
        }
        let vouch = Vouch { by, code };
        store::set(&env, &DataKey::Vouch(payee_hash.clone()), &vouch);
        Vouched {
            payee_hash,
            by: vouch.by,
        }
        .publish(&env);
        Ok(())
    }

    /// Says where a supplier is paid.
    // The address signs, which shows that it works. Only who has the code can
    // make `signature`. When there is an address already, the new one waits,
    // and the old one or an approver can stop it.
    pub fn link_payee(
        env: Env,
        payee_hash: BytesN<32>,
        address: Address,
        signature: BytesN<64>,
    ) -> Result<(), Error> {
        let config = store::config_if_running(&env)?;
        let key = DataKey::Vouch(payee_hash.clone());
        let vouch: Vouch = store::get(&env, &key).ok_or(Error::NotVouched)?;
        if approvers::person(&config, &vouch.by).is_none() {
            return Err(Error::NotApprover);
        }
        if vouch.by == address {
            return Err(Error::SamePerson);
        }
        let mut said = env.current_contract_address().to_xdr(&env);
        said.append(payee_hash.as_ref());
        said.append(&address.clone().to_xdr(&env));
        env.crypto().ed25519_verify(&vouch.code, &said, &signature);
        address.require_auth();
        store::remove(&env, &key);

        if store::get::<Payee>(&env, &DataKey::Payee(payee_hash.clone())).is_some() {
            return start_change(&env, &config, payee_hash, address, vouch.by);
        }
        let payee = Payee {
            address: address.clone(),
            linked_by: vouch.by.clone(),
        };
        store::set(&env, &DataKey::Payee(payee_hash.clone()), &payee);
        PayeeLinked {
            payee_hash,
            address,
            by: vouch.by,
        }
        .publish(&env);
        Ok(())
    }

    /// Asks to move a supplier to a new address. The old address signs.
    pub fn request_change(env: Env, payee_hash: BytesN<32>, new: Address) -> Result<(), Error> {
        let config = store::config_if_running(&env)?;
        let old = linked_payee(&env, &payee_hash)?.address;
        old.require_auth();
        start_change(&env, &config, payee_hash, new, old)
    }

    /// Puts a requested change into use once its wait is over.
    // Anyone may call.
    pub fn apply_change(env: Env, payee_hash: BytesN<32>) -> Result<(), Error> {
        let config = store::config_if_running(&env)?;
        let key = DataKey::Change(payee_hash.clone());
        let change: Change = store::get(&env, &key).ok_or(Error::NoChange)?;
        require_wait_over(&env, Some(change.ready_at))?;
        let old = linked_payee(&env, &payee_hash)?;
        // A supplier's own change does not hide who vouched for that supplier.
        let linked_by = if change.by == old.address {
            old.linked_by
        } else if approvers::person(&config, &change.by).is_some() {
            change.by
        } else {
            return Err(Error::NotApprover);
        };
        let payee = Payee {
            address: change.new.clone(),
            linked_by,
        };
        store::set(&env, &DataKey::Payee(payee_hash.clone()), &payee);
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
        if by == linked_payee(&env, &payee_hash)?.address {
            by.require_auth();
        } else {
            approvers::require(&store::config(&env), &by)?;
        }
        let key = DataKey::Change(payee_hash.clone());
        if store::get::<Change>(&env, &key).is_none() {
            return Err(Error::NoChange);
        }
        store::remove(&env, &key);
        ChangeCancelled { payee_hash, by }.publish(&env);
        Ok(())
    }
}

/// Lets a new address of a supplier wait. Approvers and the old address can
/// stop it until then.
pub fn start_change(
    env: &Env,
    config: &Config,
    payee_hash: BytesN<32>,
    new: Address,
    by: Address,
) -> Result<(), Error> {
    if new == linked_payee(env, &payee_hash)?.address || new == env.current_contract_address() {
        return Err(Error::BadAddress);
    }
    let key = DataKey::Change(payee_hash.clone());
    if store::get::<Change>(env, &key).is_some() {
        return Err(Error::ChangePending);
    }
    let now = env.ledger().timestamp();
    let ready_at = now.checked_add(config.change_wait).ok_or(Error::Overflow)?;
    let change = Change {
        new: new.clone(),
        by: by.clone(),
        ready_at,
    };
    store::set(env, &key, &change);
    ChangeRequested {
        payee_hash,
        new,
        by,
        ready_at,
    }
    .publish(env);
    Ok(())
}

pub fn linked_payee(env: &Env, payee_hash: &BytesN<32>) -> Result<Payee, Error> {
    store::get(env, &DataKey::Payee(payee_hash.clone())).ok_or(Error::NotLinked)
}
