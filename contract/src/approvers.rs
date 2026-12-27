//! Who belongs to the company, who may approve, and when one person is not enough.
//!
//! An approval counts only while the person who gave it is an approver. A
//! removed address can never come back, so its old approvals stay worthless.

use soroban_sdk::{Address, Env, IntoVal, Val, Vec};

use crate::{
    store,
    types::{Batch, Config, DataKey, Error, Payee, Person},
};

/// Most batches one person may approve alone within the window. It keeps the
/// list of them small.
pub const MAX_ALONE: u32 = 100;

impl Person {
    pub fn may_approve(&self) -> bool {
        self.address != self.page
    }
}

pub fn person(config: &Config, who: &Address) -> Option<Person> {
    config.people.iter().find(|p| p.address == *who)
}

pub fn is_approver(config: &Config, who: &Address) -> bool {
    person(config, who).is_some_and(|p| p.may_approve())
}

/// Checks that `who` is an approver of this company and signed the call, with
/// the wallet and in the company's own page.
pub fn require(config: &Config, who: &Address) -> Result<(), Error> {
    let person = person(config, who).filter(Person::may_approve);
    let person = person.ok_or(Error::NotApprover)?;
    person.address.require_auth();
    person.page.require_auth();
    Ok(())
}

/// The same for a part of what the call says.
pub fn require_for(
    config: &Config,
    who: &Address,
    what: impl IntoVal<Env, Vec<Val>>,
) -> Result<(), Error> {
    let person = person(config, who).filter(Person::may_approve);
    let person = person.ok_or(Error::NotApprover)?;
    let what = what.into_val(who.env());
    person.address.require_auth_for_args(what.clone());
    person.page.require_auth_for_args(what);
    Ok(())
}

/// True when `who` is the second of two approvers to ask for the same thing.
/// `first` does not count if that person was removed.
pub fn is_second(config: &Config, first: &Option<Address>, who: &Address) -> Result<bool, Error> {
    match first {
        Some(first) if first == who => Err(Error::SamePerson),
        Some(first) => Ok(is_approver(config, first)),
        None => Ok(false),
    }
}

/// True when two people asked for a change and both are still approvers.
pub fn both_still(config: &Config, first: &Address, second: &Option<Address>) -> bool {
    let second = second.as_ref();
    is_approver(config, first) && second.is_some_and(|who| is_approver(config, who))
}

/// The people whose approval of a batch still counts, the first one first.
pub fn of_batch(config: &Config, batch: &Batch) -> Vec<Address> {
    let mut people = Vec::new(config.people.env());
    for who in [Some(&batch.first), batch.second.as_ref()] {
        if let Some(who) = who.filter(|who| is_approver(config, who)) {
            people.push_back(who.clone());
        }
    }
    people
}

pub fn are_enough(config: &Config, batch: &Batch) -> bool {
    let needed = if batch.needs_two { 2 } else { 1 };
    of_batch(config, batch).len() >= needed
}

/// True when `people` include someone other than the person who vouched for the
/// payee. Otherwise one person could let in an own wallet and pay it alone.
pub fn include_another(people: &Vec<Address>, payee: &Payee) -> bool {
    people.iter().any(|who| who != payee.linked_by)
}

/// Checks a list of people: two approvers or more, and no address twice.
pub fn check(people: &Vec<Person>) -> Result<(), Error> {
    let mut seen = Vec::new(people.env());
    for person in people.iter() {
        let twice = seen.contains(&person.address) || seen.contains(&person.page);
        if twice {
            return Err(Error::BadAddress);
        }
        seen.push_back(person.address);
        seen.push_back(person.page);
    }
    if people.iter().filter(Person::may_approve).count() < 2 {
        return Err(Error::TooFewApprovers);
    }
    Ok(())
}

/// The list of people after a change, if the change is allowed.
pub fn after_change(
    env: &Env,
    config: &Config,
    remove: &Option<Address>,
    add: &Option<Person>,
) -> Result<Vec<Person>, Error> {
    if remove.is_none() && add.is_none() {
        return Err(Error::BadAddress);
    }
    let mut people = config.people.clone();
    if let Some(old) = remove {
        let place = people.iter().position(|p| p.address == *old);
        people.remove(place.ok_or(Error::NotApprover)? as u32);
    }
    if let Some(new) = add {
        // Replacing a person by the same one with another page key is how an
        // approver goes on in another browser.
        let removed = DataKey::Removed(new.address.clone());
        if store::get::<bool>(env, &removed).is_some() || config.people.contains(new) {
            return Err(Error::BadAddress);
        }
        people.push_back(new.clone());
    }
    check(&people)?;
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
