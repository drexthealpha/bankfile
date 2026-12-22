//! Setting up a company.

use super::*;

#[test]
fn setup_is_stored() {
    let c = Company::new();
    let expected = Config {
        approvers: vec![&c.env, c.alice.clone(), c.bob.clone(), c.carol.clone()],
        token: c.token.address.clone(),
        limit: LIMIT,
        change_wait: WAIT,
        window: WINDOW,
        paused: false,
    };
    assert_eq!(c.contract.config(), expected);
}

fn try_setup(names: &[usize], limit: i128, wait: u64, window: u64) {
    let env = Env::default();
    let people = [Address::generate(&env), Address::generate(&env)];
    let mut approvers = Vec::new(&env);
    names
        .iter()
        .for_each(|i| approvers.push_back(people[*i].clone()));
    env.register(
        BankFile,
        (approvers, Address::generate(&env), limit, wait, window),
    );
}

#[test]
#[should_panic(expected = "Error(Contract, #1)")]
fn setup_needs_two_approvers() {
    try_setup(&[0], LIMIT, WAIT, WINDOW);
}

#[test]
#[should_panic(expected = "Error(Contract, #1)")]
fn setup_refuses_the_same_approver_twice() {
    try_setup(&[0, 1, 0], LIMIT, WAIT, WINDOW);
}

#[test]
#[should_panic(expected = "Error(Contract, #1)")]
fn setup_refuses_a_negative_limit() {
    try_setup(&[0, 1], -1, WAIT, WINDOW);
}

#[test]
#[should_panic(expected = "Error(Contract, #1)")]
fn setup_refuses_no_window() {
    try_setup(&[0, 1], LIMIT, WAIT, 0);
}

#[test]
#[should_panic(expected = "Error(Contract, #1)")]
fn setup_refuses_no_wait() {
    try_setup(&[0, 1], LIMIT, 0, WINDOW);
}
