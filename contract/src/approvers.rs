//! Who counts as an approver, and when one person is not enough.
//!
//! An approval counts only while the person who gave it is an approver. A
//! removed address can never come back, so its old approvals stay worthless.

use soroban_sdk::{Address, Env, Vec};

use crate::{
    store,
    types::{Batch, Config, DataKey, Error, Payee},
};

/// Most batches one person may approve alone within the window. It keeps the
/// list of them small.
pub const MAX_ALONE: u32 = 100;

/// Checks that `who` is an approver of this company and signed the call.
pub fn require(config: &Config, who: &Address) -> Result<(), Error> {
    if !config.approvers.contains(who) {
        return Err(Error::NotApprover);
    }
    who.require_auth();
    Ok(())
}

/// True when `who` is the second of two approvers to ask for the same thing.
/// `first` does not count if that person was removed.
pub fn is_second(config: &Config, first: &Option<Address>, who: &Address) -> Result<bool, Error> {
    match first {
        Some(first) if first == who => Err(Error::SamePerson),
        Some(first) => Ok(config.approvers.contains(first)),
        None => Ok(false),
    }
}

/// True when two people asked for a change and both are still approvers.
pub fn both_still(config: &Config, first: &Address, second: &Option<Address>) -> bool {
    let second = second.as_ref();
    config.approvers.contains(first) && second.is_some_and(|who| config.approvers.contains(who))
}

/// The people whose approval of a batch still counts, the first one first.
pub fn of_batch(config: &Config, batch: &Batch) -> Vec<Address> {
    let mut people = Vec::new(config.approvers.env());
    for who in [Some(&batch.first), batch.second.as_ref()] {
        if let Some(who) = who.filter(|who| config.approvers.contains(*who)) {
            people.push_back(who.clone());
        }
    }
    people
}

pub fn are_enough(config: &Config, batch: &Batch) -> bool {
    let needed = if batch.needs_two { 2 } else { 1 };
    of_batch(config, batch).len() >= needed
}

/// True when `people` include someone other than the approver who linked the
/// payee. Otherwise one person could link an own wallet and pay it alone.
pub fn include_another(people: &Vec<Address>, payee: &Payee) -> bool {
    people.iter().any(|who| Some(who) != payee.linked_by)
}

/// The list of approvers after a change, if the change is allowed.
pub fn after_change(
    env: &Env,
    config: &Config,
    remove: &Option<Address>,
    add: &Option<Address>,
) -> Result<Vec<Address>, Error> {
    if remove.is_none() && add.is_none() {
        return Err(Error::BadAddress);
    }
    let mut people = config.approvers.clone();
    if let Some(old) = remove {
        let place = people.first_index_of(old).ok_or(Error::NotApprover)?;
        people.remove(place);
    }
    if let Some(new) = add {
        let removed_before = store::get::<bool>(env, &DataKey::Removed(new.clone())).is_some();
        if config.approvers.contains(new) || removed_before {
            return Err(Error::BadAddress);
        }
        people.push_back(new.clone());
    }
    if people.len() < 2 {
        return Err(Error::TooFewApprovers);
    }
    Ok(people)
}

// ---- What one person may approve alone ----

/// Time and total of each batch that one person approved within the window.
fn alone(env: &Env, config: &Config) -> Vec<(u64, i128)> {
    let now = env.ledger().timestamp();
    let mut recent = Vec::new(env);
    let all: Option<Vec<(u64, i128)>> = store::get(env, &DataKey::Alone);
    for (at, total) in all.iter().flatten() {
        if now - at < config.window {
            recent.push_back((at, total));
        }
    }
    recent
}

/// How much more can be approved now by one person.
// The sum is over all approvers together. Counted per person, two people could
// each approve half of a large payment without either seeing the whole.
pub fn left_for_one(env: &Env, config: &Config) -> i128 {
    let recent = alone(env, config);
    if recent.len() >= MAX_ALONE {
        return 0;
    }
    // Cannot overflow: `count_alone` keeps the sum within the limit.
    config.limit - recent.iter().map(|(_, total)| total).sum::<i128>()
}

/// Counts a batch as approved by one person. False, and not counted, when it
/// needs two.
pub fn count_alone(env: &Env, config: &Config, total: i128) -> bool {
    if total > left_for_one(env, config) {
        return false;
    }
    let mut recent = alone(env, config);
    recent.push_back((env.ledger().timestamp(), total));
    store::set(env, &DataKey::Alone, &recent);
    true
}
