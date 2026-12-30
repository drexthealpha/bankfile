//! Changes of the people, which two approvers ask for, and the emergency stop.

use soroban_sdk::{contractimpl, xdr::ToXdr, Address, Env};

use crate::{
    approvers, require_wait_over, store, types::*, wait_if, BankFile, BankFileArgs, BankFileClient,
};

#[contractimpl]
impl BankFile {
    // These calls also work while paused, or a stolen key could prevent its
    // own removal.

    /// Asks to remove a person, add one, or replace one by another.
    // Two approvers make the same request. The wait starts with the second.
    // Requests for different people wait side by side: none blocks another.
    pub fn request_approver_change(
        env: Env,
        remove: Option<Address>,
        add: Option<Person>,
        by: Address,
    ) -> Result<(), Error> {
        let config = store::config(&env);
        approvers::require(&config, &by)?;
        approvers::after_change(&env, &config, &remove, &add)?;

        let key = change_of_people(&env, &remove, &add);
        let waiting: Option<ApproverChange> = store::get(&env, &key);
        if waiting.as_ref().is_some_and(|w| w.ready_at.is_some()) {
            return Err(Error::ChangePending);
        }
        let first = waiting.map(|w| w.by);
        let complete = approvers::is_second(&config, &first, &by)?;
        let ready_at = wait_if(&env, &config, complete)?;
        let change = ApproverChange {
            by: first.filter(|_| complete).unwrap_or(by.clone()),
            second: complete.then(|| by.clone()),
            ready_at,
        };
        store::set(&env, &key, &change);
        ApproverChangeRequested {
            remove,
            add,
            by,
            ready_at,
        }
        .publish(&env);
        Ok(())
    }

    /// Puts a requested change of the people into use once its wait is over.
    // Anyone may call, but the new person must sign, with the wallet and in the
    // company's page, to show that both work.
    pub fn apply_approver_change(
        env: Env,
        remove: Option<Address>,
        add: Option<Person>,
    ) -> Result<(), Error> {
        let mut config = store::config(&env);
        let key = change_of_people(&env, &remove, &add);
        let change: ApproverChange = store::get(&env, &key).ok_or(Error::NoChange)?;
        require_wait_over(&env, change.ready_at)?;
        if !approvers::both_still(&config, &change.by, &change.second) {
            return Err(Error::NotApprover);
        }
        config.people = approvers::after_change(&env, &config, &remove, &add)?;
        if let Some(new) = &add {
            new.address.require_auth();
            if new.may_approve() {
                new.page.require_auth();
            }
        }
        let stays = |old: &&Address| add.as_ref().is_some_and(|new| new.address == **old);
        if let Some(old) = remove.as_ref().filter(|old| !stays(old)) {
            store::set(&env, &DataKey::Removed(old.clone()), &true);
        }
        store::save_config(&env, &config);
        store::remove(&env, &key);
        ApproverChangeApplied { remove, add }.publish(&env);
        Ok(())
    }

    /// Stops a waiting change of the people.
    // Any one approver may do it, except the one who would be removed.
    pub fn cancel_approver_change(
        env: Env,
        remove: Option<Address>,
        add: Option<Person>,
        by: Address,
    ) -> Result<(), Error> {
        approvers::require(&store::config(&env), &by)?;
        if remove.as_ref() == Some(&by) {
            return Err(Error::SamePerson);
        }
        let key = change_of_people(&env, &remove, &add);
        if store::get::<ApproverChange>(&env, &key).is_none() {
            return Err(Error::NoChange);
        }
        store::remove(&env, &key);
        ApproverChangeCancelled { remove, add, by }.publish(&env);
        Ok(())
    }

    /// Stops all payments, approvals and payee changes.
    // One approver is enough. Pausing again throws away a first vote to
    // resume.
    pub fn pause(env: Env, approver: Address) -> Result<(), Error> {
        let mut config = store::config(&env);
        approvers::require(&config, &approver)?;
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
        approvers::require(&config, &approver)?;
        if !config.paused {
            return Err(Error::NotPaused);
        }
        let votes = env.storage().instance();
        let first = votes.get(&DataKey::ResumeVote);
        if !approvers::is_second(&config, &first, &approver)? {
            votes.set(&DataKey::ResumeVote, &approver);
            return Ok(false);
        }
        votes.remove(&DataKey::ResumeVote);
        config.paused = false;
        store::save_config(&env, &config);
        PauseChanged {
            paused: false,
            approver,
        }
        .publish(&env);
        Ok(true)
    }
}

pub fn change_of_people(env: &Env, remove: &Option<Address>, add: &Option<Person>) -> DataKey {
    let said = (remove.clone(), add.clone()).to_xdr(env);
    DataKey::ApproverChange(env.crypto().sha256(&said).to_bytes())
}
