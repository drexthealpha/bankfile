//! Tests, grouped by the payment rule they check.
//! Unless a test says otherwise, every signature is accepted by the test host.

extern crate std;

use ed25519_dalek::{Signer, SigningKey};
use soroban_sdk::{
    testutils::{
        storage::{Instance as _, Persistent as _},
        Address as _, Events as _, Ledger as _,
    },
    token::{StellarAssetClient, TokenClient},
    vec,
    xdr::{
        self, HashIdPreimage, HashIdPreimageSorobanAuthorization, InvokeContractArgs, Limits,
        ScVal, SorobanAddressCredentials, SorobanAuthorizationEntry, SorobanAuthorizedFunction,
        SorobanAuthorizedInvocation, SorobanCredentials, VecM, WriteXdr,
    },
    Address, BytesN, Env, Event as _, IntoVal, TryFromVal, Val, Vec,
};
use std::vec::Vec as StdVec;
use test_wallet::TestWallet;

use crate::{
    merkle, store::CODE_LIFE, BankFile, BankFileClient, Config, DataKey, Error, Line,
    MAX_APPROVAL_TIME,
};

const START: u64 = 1_800_000_000;
const EXPIRES: u64 = START + 3600;
const LIMIT: i128 = 1_000;
const WAIT: u64 = 60;
const FUNDS: i128 = 1_000_000;

/// Checks that a `try_` call was refused by this contract with `$error`.
macro_rules! assert_refused {
    ($call:expr, $error:expr) => {
        assert_eq!($call.err().expect("must be refused"), Ok($error))
    };
}

struct Company {
    env: Env,
    contract: BankFileClient<'static>,
    token: TokenClient<'static>,
    alice: Address,
    bob: Address,
    carol: Address,
}

impl Company {
    fn new() -> Self {
        let env = Env::default();
        env.mock_all_auths();
        env.ledger().set_timestamp(START);
        let token = env
            .register_stellar_asset_contract_v2(Address::generate(&env))
            .address();
        let [alice, bob, carol] = [(); 3].map(|_| Address::generate(&env));
        let approvers = vec![&env, alice.clone(), bob.clone(), carol.clone()];
        let id = env.register(BankFile, (approvers, token.clone(), LIMIT, WAIT));
        StellarAssetClient::new(&env, &token).mint(&id, &FUNDS);
        Company {
            contract: BankFileClient::new(&env, &id),
            token: TokenClient::new(&env, &token),
            env,
            alice,
            bob,
            carol,
        }
    }

    fn hash(&self, n: u8) -> BytesN<32> {
        BytesN::from_array(&self.env, &[n; 32])
    }

    /// Links supplier `n` to a new address.
    fn supplier(&self, n: u8) -> Address {
        let address = Address::generate(&self.env);
        self.contract
            .link_payee(&self.hash(n), &address, &self.alice);
        address
    }

    /// A line without its proof. Key and payee are given as small numbers.
    fn line(&self, key: u8, seq: u32, payee: u8, amount: i128) -> Line {
        Line {
            seq,
            ..self.joined_line(&[key], payee, amount)
        }
    }

    /// A first payment that covers several invoices.
    fn joined_line(&self, keys: &[u8], payee: u8, amount: i128) -> Line {
        let hashes: StdVec<_> = keys.iter().map(|k| self.hash(*k)).collect();
        Line {
            keys: Vec::from_slice(&self.env, &hashes),
            seq: 1,
            payee_hash: self.hash(payee),
            amount,
            proof: vec![&self.env],
        }
    }

    /// Builds the hash tree, fills in the proofs and returns the root.
    fn seal(&self, lines: &mut [Line]) -> BytesN<32> {
        let mut level: StdVec<_> = lines.iter().map(|l| self.contract.line_hash(l)).collect();
        let mut place: StdVec<usize> = (0..lines.len()).collect();
        while level.len() > 1 {
            for (line, at) in lines.iter_mut().zip(place.iter_mut()) {
                if let Some(sibling) = level.get(*at ^ 1) {
                    line.proof.push_back(sibling.clone());
                }
                *at /= 2;
            }
            level = level
                .chunks(2)
                .map(|pair| match pair {
                    [a, b] => merkle::node(&self.env, a, b),
                    [odd] => odd.clone(),
                    _ => unreachable!(),
                })
                .collect();
        }
        level[0].clone()
    }

    /// Seals the lines and has Alice approve them.
    fn approved(&self, mut lines: StdVec<Line>) -> (BytesN<32>, Vec<Line>) {
        let root = self.seal(&mut lines);
        let total = lines.iter().map(|l| l.amount).sum();
        self.contract
            .approve(&root, &total, &(lines.len() as u32), &EXPIRES, &self.alice);
        (root, Vec::from_slice(&self.env, &lines))
    }

    /// Pays one line in a batch of its own.
    fn pay_one(&self, line: Line) {
        let (root, lines) = self.approved(std::vec![line]);
        self.contract.pay(&root, &lines);
    }

    fn balance(&self, who: &Address) -> i128 {
        self.token.balance(who)
    }
}

// ---- Setup ----

#[test]
fn setup_is_stored() {
    let c = Company::new();
    let expected = Config {
        approvers: vec![&c.env, c.alice.clone(), c.bob.clone(), c.carol.clone()],
        token: c.token.address.clone(),
        limit: LIMIT,
        change_wait: WAIT,
        paused: false,
    };
    assert_eq!(c.contract.config(), expected);
}

fn try_setup(names: &[usize], limit: i128, wait: u64) {
    let env = Env::default();
    let people = [Address::generate(&env), Address::generate(&env)];
    let mut approvers = Vec::new(&env);
    names
        .iter()
        .for_each(|i| approvers.push_back(people[*i].clone()));
    env.register(BankFile, (approvers, Address::generate(&env), limit, wait));
}

#[test]
#[should_panic(expected = "Error(Contract, #1)")]
fn setup_needs_two_approvers() {
    try_setup(&[0], LIMIT, WAIT);
}

#[test]
#[should_panic(expected = "Error(Contract, #1)")]
fn setup_refuses_the_same_approver_twice() {
    try_setup(&[0, 1, 0], LIMIT, WAIT);
}

#[test]
#[should_panic(expected = "Error(Contract, #1)")]
fn setup_refuses_a_negative_limit() {
    try_setup(&[0, 1], -1, WAIT);
}

#[test]
#[should_panic(expected = "Error(Contract, #1)")]
fn setup_refuses_no_wait() {
    try_setup(&[0, 1], LIMIT, 0);
}

// ---- Rules 1 and 2: a key pays once, more needs a second person ----

#[test]
fn rule1_a_line_is_paid_and_recorded() {
    let c = Company::new();
    let supplier = c.supplier(1);
    c.pay_one(c.line(10, 1, 1, 300));
    assert_eq!(c.balance(&supplier), 300);
    assert_eq!(c.balance(&c.contract.address), FUNDS - 300);
    let paid = c.contract.paid(&c.hash(10));
    assert_eq!((paid.total, paid.count, paid.last_seq), (300, 1, 1));
    assert_eq!(c.contract.paid(&c.hash(11)).count, 0);
}

#[test]
fn rule1_the_same_batch_cannot_be_paid_twice() {
    let c = Company::new();
    let supplier = c.supplier(1);
    let (root, lines) = c.approved(std::vec![c.line(10, 1, 1, 300)]);
    c.contract.pay(&root, &lines);
    assert_refused!(c.contract.try_pay(&root, &lines), Error::AlreadyPaid);
    assert_eq!(c.balance(&supplier), 300);
}

#[test]
fn rule1_a_remade_file_with_another_amount_is_refused() {
    let c = Company::new();
    let supplier = c.supplier(1);
    c.pay_one(c.line(10, 1, 1, 300));
    let (root, lines) = c.approved(std::vec![c.line(10, 1, 1, 301)]);
    assert_refused!(c.contract.try_pay(&root, &lines), Error::AlreadyPaid);
    assert_eq!(c.balance(&supplier), 300);
}

#[test]
fn rule1_the_same_key_twice_in_one_batch_pays_nothing() {
    let c = Company::new();
    let supplier = c.supplier(1);
    let (root, lines) = c.approved(std::vec![c.line(10, 1, 1, 5), c.line(10, 1, 1, 6)]);
    assert_refused!(c.contract.try_pay(&root, &lines), Error::AlreadyPaid);
    assert_eq!(c.balance(&supplier), 0);
    assert_eq!(c.contract.paid(&c.hash(10)).count, 0);
}

#[test]
fn rule2_a_second_person_can_allow_one_more_payment() {
    let c = Company::new();
    let supplier = c.supplier(1);
    c.pay_one(c.line(10, 1, 1, 300));
    c.contract
        .approve_repeat(&c.hash(10), &2, &200, &c.hash(1), &c.bob);
    let (root, lines) = c.approved(std::vec![c.line(10, 2, 1, 200)]);
    c.contract.pay(&root, &lines);
    assert_eq!(c.balance(&supplier), 500);
    let paid = c.contract.paid(&c.hash(10));
    assert_eq!((paid.total, paid.count, paid.last_seq), (500, 2, 2));
    assert_eq!(c.contract.repeat(&c.hash(10)), None);
    assert_refused!(c.contract.try_pay(&root, &lines), Error::AlreadyPaid);
}

#[test]
fn rule2_a_repeat_without_permission_is_refused() {
    let c = Company::new();
    c.supplier(1);
    c.pay_one(c.line(10, 1, 1, 300));
    let (root, lines) = c.approved(std::vec![c.line(10, 2, 1, 200)]);
    assert_refused!(c.contract.try_pay(&root, &lines), Error::RepeatNotApproved);
}

#[test]
fn rule2_the_batch_approver_cannot_also_allow_the_repeat() {
    let c = Company::new();
    c.supplier(1);
    c.pay_one(c.line(10, 1, 1, 300));
    c.contract
        .approve_repeat(&c.hash(10), &2, &200, &c.hash(1), &c.alice);
    let (root, lines) = c.approved(std::vec![c.line(10, 2, 1, 200)]);
    assert_refused!(c.contract.try_pay(&root, &lines), Error::RepeatNotApproved);
}

#[test]
fn rule2_a_repeat_must_match_amount_and_payee() {
    let c = Company::new();
    c.supplier(1);
    c.supplier(2);
    c.pay_one(c.line(10, 1, 1, 300));
    for (amount, payee) in [(199, 1), (200, 2)] {
        c.contract
            .approve_repeat(&c.hash(10), &2, &amount, &c.hash(payee), &c.bob);
        let (root, lines) = c.approved(std::vec![c.line(10, 2, 1, 200)]);
        assert_refused!(c.contract.try_pay(&root, &lines), Error::RepeatNotApproved);
        c.contract.cancel(&root, &c.alice);
    }
}

#[test]
fn rule2_repeat_permission_needs_a_paid_key_and_the_next_number() {
    let c = Company::new();
    c.supplier(1);
    let allow = |seq: u32, amount: i128, who: &Address| {
        c.contract
            .try_approve_repeat(&c.hash(10), &seq, &amount, &c.hash(1), who)
    };
    assert_refused!(allow(1, 200, &c.bob), Error::BadSequence);
    c.pay_one(c.line(10, 1, 1, 300));
    assert_refused!(allow(1, 200, &c.bob), Error::BadSequence);
    assert_refused!(allow(3, 200, &c.bob), Error::BadSequence);
    assert_refused!(allow(2, 0, &c.bob), Error::BadAmount);
    let stranger = Address::generate(&c.env);
    assert_refused!(allow(2, 200, &stranger), Error::NotApprover);
}

#[test]
fn rule2_sequence_numbers_cannot_be_skipped() {
    let c = Company::new();
    c.supplier(1);
    for seq in [0, 2, u32::MAX] {
        let (root, lines) = c.approved(std::vec![c.line(10, seq, 1, 5)]);
        assert_refused!(c.contract.try_pay(&root, &lines), Error::BadSequence);
    }
}

// ---- Lines that pay several invoices ----

#[test]
fn joined_a_line_marks_every_invoice_as_paid() {
    let c = Company::new();
    let supplier = c.supplier(1);
    c.pay_one(c.joined_line(&[10, 11], 1, 300));
    assert_eq!(c.balance(&supplier), 300);
    for key in [10, 11] {
        let paid = c.contract.paid(&c.hash(key));
        assert_eq!((paid.total, paid.last_seq, paid.joined), (300, 1, 2));
    }
}

/// Pays `first`, then checks that `second` is refused and changes nothing.
fn assert_second_refused(first: &[u8], second: &[u8]) {
    let c = Company::new();
    let supplier = c.supplier(1);
    c.pay_one(c.joined_line(first, 1, 100));
    let (root, lines) = c.approved(std::vec![c.joined_line(second, 1, 50)]);
    assert_refused!(c.contract.try_pay(&root, &lines), Error::AlreadyPaid);
    assert_eq!(c.balance(&supplier), 100);
    for key in second.iter().filter(|k| !first.contains(k)) {
        assert_eq!(c.contract.paid(&c.hash(*key)).count, 0);
    }
}

#[test]
fn joined_one_used_invoice_holds_the_whole_line() {
    assert_second_refused(&[10], &[10, 11]);
    assert_second_refused(&[11], &[10, 11]);
}

#[test]
fn joined_an_invoice_paid_in_a_joined_line_is_not_paid_alone() {
    assert_second_refused(&[10, 11], &[11]);
    assert_second_refused(&[10, 11], &[10]);
    assert_second_refused(&[10, 11], &[11, 10]);
}

#[test]
fn joined_the_same_invoice_in_two_lines_of_a_batch_pays_nothing() {
    let c = Company::new();
    let supplier = c.supplier(1);
    let (root, lines) = c.approved(std::vec![
        c.joined_line(&[10, 11], 1, 5),
        c.joined_line(&[12, 11], 1, 6)
    ]);
    assert_refused!(c.contract.try_pay(&root, &lines), Error::AlreadyPaid);
    assert_eq!(c.balance(&supplier), 0);
    // Also when the lines are sent one by one.
    c.contract.pay(&root, &lines.slice(0..1));
    assert_refused!(
        c.contract.try_pay(&root, &lines.slice(1..2)),
        Error::AlreadyPaid
    );
}

#[test]
fn joined_the_same_invoice_twice_in_a_line_is_refused() {
    let c = Company::new();
    c.supplier(1);
    let (root, lines) = c.approved(std::vec![c.joined_line(&[10, 11, 10], 1, 5)]);
    assert_refused!(c.contract.try_pay(&root, &lines), Error::RepeatedKey);
    assert_eq!(c.contract.paid(&c.hash(10)).count, 0);
}

#[test]
fn joined_up_to_twenty_invoices_fit_in_a_line() {
    let c = Company::new();
    let supplier = c.supplier(1);
    let keys: StdVec<u8> = (100..121).collect();
    let (root, lines) = c.approved(std::vec![c.joined_line(&keys, 1, 5)]);
    assert_refused!(c.contract.try_pay(&root, &lines), Error::TooManyKeys);
    c.pay_one(c.joined_line(&keys[..20], 1, 5));
    assert_eq!(c.balance(&supplier), 5);
    assert_eq!(c.contract.paid(&c.hash(119)).joined, 20);
    assert_eq!(c.contract.paid(&c.hash(120)).count, 0);
}

#[test]
fn joined_a_line_needs_a_reference_for_every_invoice() {
    let c = Company::new();
    c.supplier(1);
    for keys in [&[][..], &[10, 0]] {
        let (root, lines) = c.approved(std::vec![c.joined_line(keys, 1, 5)]);
        assert_refused!(c.contract.try_pay(&root, &lines), Error::NoReference);
    }
}

#[test]
fn joined_the_approval_fixes_the_list_and_its_order() {
    let c = Company::new();
    c.supplier(1);
    let (root, lines) = c.approved(std::vec![c.joined_line(&[10, 11], 1, 5)]);
    for keys in [&[11, 10][..], &[10], &[10, 12], &[10, 11, 12]] {
        let changed = vec![&c.env, c.joined_line(keys, 1, 5)];
        assert_refused!(c.contract.try_pay(&root, &changed), Error::LineNotInBatch);
    }
    c.contract.pay(&root, &lines);
}

#[test]
fn joined_a_repeat_names_one_invoice_only() {
    let c = Company::new();
    let supplier = c.supplier(1);
    c.pay_one(c.joined_line(&[10, 11], 1, 100));
    for key in [10, 11] {
        c.contract
            .approve_repeat(&c.hash(key), &2, &7, &c.hash(1), &c.bob);
    }
    let both = Line {
        seq: 2,
        ..c.joined_line(&[10, 11], 1, 7)
    };
    let (root, lines) = c.approved(std::vec![both]);
    assert_refused!(c.contract.try_pay(&root, &lines), Error::BadSequence);
    c.pay_one(c.line(11, 2, 1, 7));
    assert_eq!(c.balance(&supplier), 107);
    assert_eq!(c.contract.paid(&c.hash(10)).last_seq, 1);
}

// ---- Rule 3: no invoice reference ----

#[test]
fn rule3_a_line_without_a_reference_is_refused() {
    let c = Company::new();
    let supplier = c.supplier(1);
    let (root, lines) = c.approved(std::vec![c.line(0, 1, 1, 5)]);
    assert_refused!(c.contract.try_pay(&root, &lines), Error::NoReference);
    // The same line with a reference is fine.
    c.pay_one(c.line(10, 1, 1, 5));
    assert_eq!(c.balance(&supplier), 5);
}

// ---- Rule 4: approvals fix every detail ----

#[test]
fn rule4_one_approval_is_enough_up_to_the_limit() {
    let c = Company::new();
    let supplier = c.supplier(1);
    c.pay_one(c.line(10, 1, 1, LIMIT));
    assert_eq!(c.balance(&supplier), LIMIT);
}

#[test]
fn rule4_above_the_limit_a_second_person_must_approve() {
    let c = Company::new();
    let supplier = c.supplier(1);
    let total = LIMIT + 1;
    let (root, lines) = c.approved(std::vec![c.line(10, 1, 1, total)]);
    assert_refused!(
        c.contract.try_pay(&root, &lines),
        Error::SecondApprovalNeeded
    );
    let approve =
        |total: i128, who: &Address| c.contract.try_approve(&root, &total, &1, &EXPIRES, who);
    assert_refused!(approve(total, &c.alice), Error::SamePerson);
    assert_refused!(approve(total + 1, &c.bob), Error::BatchMismatch);
    assert_refused!(
        c.contract.try_pay(&root, &lines),
        Error::SecondApprovalNeeded
    );
    assert!(approve(total, &c.bob).is_ok());
    assert_refused!(approve(total, &c.carol), Error::AlreadyApproved);
    c.contract.pay(&root, &lines);
    assert_eq!(c.balance(&supplier), total);
}

#[test]
fn rule4_any_changed_detail_is_refused() {
    let c = Company::new();
    c.supplier(1);
    c.supplier(2);
    let (root, lines) = c.approved(std::vec![c.line(10, 1, 1, 100), c.line(11, 1, 2, 200)]);
    let good = lines.get(0).unwrap();
    let changed = [
        Line {
            amount: 101,
            ..good.clone()
        },
        Line {
            payee_hash: c.hash(2),
            ..good.clone()
        },
        Line {
            keys: vec![&c.env, c.hash(12)],
            ..good.clone()
        },
        Line {
            seq: 2,
            ..good.clone()
        },
        Line {
            proof: vec![&c.env],
            ..good.clone()
        },
    ];
    for line in changed {
        assert_refused!(
            c.contract.try_pay(&root, &vec![&c.env, line]),
            Error::LineNotInBatch
        );
    }
    c.contract.pay(&root, &lines);
}

#[test]
fn rule4_a_line_is_bound_to_the_token() {
    let c = Company::new();
    let supplier = c.supplier(1);
    let line = c.line(10, 1, 1, 100);
    let other_token = Address::generate(&c.env);
    let root = merkle::leaf(&c.env, &line, &supplier, &other_token);
    c.contract.approve(&root, &100, &1, &EXPIRES, &c.alice);
    assert_refused!(
        c.contract.try_pay(&root, &vec![&c.env, line]),
        Error::LineNotInBatch
    );
}

#[test]
fn rule4_one_bad_line_stops_the_whole_call() {
    let c = Company::new();
    let supplier = c.supplier(1);
    let (root, mut lines) = c.approved(std::vec![c.line(10, 1, 1, 100), c.line(11, 1, 1, 200)]);
    let mut bad = lines.get(1).unwrap();
    bad.amount += 1;
    lines.set(1, bad);
    assert_refused!(c.contract.try_pay(&root, &lines), Error::LineNotInBatch);
    assert_eq!(c.balance(&supplier), 0);
    assert_eq!(c.contract.paid(&c.hash(10)).count, 0);
}

#[test]
fn rule4_understated_totals_and_counts_are_refused() {
    let c = Company::new();
    c.supplier(1);
    let mut lines = std::vec![c.line(10, 1, 1, 900), c.line(11, 1, 1, 900)];
    let root = c.seal(&mut lines);
    let lines = Vec::from_slice(&c.env, &lines);
    let attempts = [
        (1_000, 2, Error::OverBatchTotal), // sum is above the approved total
        (1_000, 1, Error::BatchMismatch),  // first line already completes the count
        (900, 1, Error::OverBatchTotal),   // more lines than approved
    ];
    for (total, count, error) in attempts {
        c.contract
            .approve(&root, &total, &count, &EXPIRES, &c.alice);
        assert_refused!(c.contract.try_pay(&root, &lines), error);
        c.contract.cancel(&root, &c.alice);
    }
}

#[test]
fn rule4_zero_negative_and_empty_are_refused() {
    let c = Company::new();
    c.supplier(1);
    let root = c.hash(99);
    for (total, count) in [(0, 1), (-1, 1), (i128::MIN, 1), (5, 0)] {
        assert_refused!(
            c.contract
                .try_approve(&root, &total, &count, &EXPIRES, &c.alice),
            Error::BadAmount
        );
    }
    c.contract.approve(&root, &5, &1, &EXPIRES, &c.alice);
    for amount in [0, -1, i128::MIN] {
        let lines = vec![&c.env, c.line(10, 1, 1, amount)];
        assert_refused!(c.contract.try_pay(&root, &lines), Error::BadAmount);
    }
    assert_refused!(c.contract.try_pay(&root, &vec![&c.env]), Error::NoLines);
}

#[test]
fn rule4_sums_that_overflow_are_refused() {
    let c = Company::new();
    c.supplier(1);
    // Within one batch.
    let mut lines = std::vec![c.line(10, 1, 1, 5), c.line(11, 1, 1, i128::MAX)];
    let root = c.seal(&mut lines);
    for who in [&c.alice, &c.bob] {
        c.contract.approve(&root, &i128::MAX, &2, &EXPIRES, who);
    }
    let lines = Vec::from_slice(&c.env, &lines);
    assert_refused!(c.contract.try_pay(&root, &lines), Error::Overflow);

    // Across payments on one key.
    c.pay_one(c.line(20, 1, 1, 5));
    c.contract
        .approve_repeat(&c.hash(20), &2, &i128::MAX, &c.hash(1), &c.bob);
    let (root, lines) = c.approved(std::vec![c.line(20, 2, 1, i128::MAX)]);
    c.contract
        .approve(&root, &i128::MAX, &1, &EXPIRES, &c.carol);
    assert_refused!(c.contract.try_pay(&root, &lines), Error::Overflow);
}

#[test]
fn rule4_a_payment_above_the_balance_is_refused_and_not_recorded() {
    let c = Company::new();
    c.supplier(1);
    let total = FUNDS + 1;
    let (root, lines) = c.approved(std::vec![c.line(10, 1, 1, total)]);
    c.contract.approve(&root, &total, &1, &EXPIRES, &c.bob);
    assert!(c.contract.try_pay(&root, &lines).is_err());
    assert_eq!(c.contract.paid(&c.hash(10)).count, 0);
}

#[test]
fn rule4_only_approvers_can_approve_and_they_must_sign() {
    let c = Company::new();
    let approve = |who: &Address| c.contract.try_approve(&c.hash(99), &5, &1, &EXPIRES, who);
    assert_refused!(approve(&Address::generate(&c.env)), Error::NotApprover);
    c.env.set_auths(&[]);
    assert!(approve(&c.alice).is_err());
    assert_eq!(c.contract.batch(&c.hash(99)), None);
}

#[test]
fn rule4_an_unknown_batch_is_refused() {
    let c = Company::new();
    c.supplier(1);
    let lines = vec![&c.env, c.line(10, 1, 1, 5)];
    assert_refused!(
        c.contract.try_pay(&c.hash(99), &lines),
        Error::BatchNotFound
    );
}

// ---- Rule 5: payees ----

#[test]
fn rule5_an_unlinked_payee_is_refused() {
    let c = Company::new();
    let supplier = Address::generate(&c.env);
    let line = c.line(10, 1, 1, 5);
    let root = merkle::leaf(&c.env, &line, &supplier, &c.token.address);
    c.contract.approve(&root, &5, &1, &EXPIRES, &c.alice);
    let lines = vec![&c.env, line];
    assert_refused!(c.contract.try_pay(&root, &lines), Error::NotLinked);
    c.contract.link_payee(&c.hash(1), &supplier, &c.alice);
    c.contract.pay(&root, &lines);
    assert_eq!(c.balance(&supplier), 5);
}

#[test]
fn rule5_linking_needs_supplier_and_approver() {
    let c = Company::new();
    let supplier = Address::generate(&c.env);
    let stranger = Address::generate(&c.env);
    let link = |address: &Address, approver: &Address| {
        c.contract.try_link_payee(&c.hash(1), address, approver)
    };
    assert_refused!(link(&supplier, &stranger), Error::NotApprover);
    assert_refused!(link(&c.alice, &c.alice), Error::SamePerson);
    assert!(link(&supplier, &c.alice).is_ok());
    let signers: StdVec<Address> = c.env.auths().into_iter().map(|(who, _)| who).collect();
    assert!(signers.contains(&supplier) && signers.contains(&c.alice));
    assert_refused!(link(&stranger, &c.alice), Error::AlreadyLinked);
    assert_eq!(c.contract.payee(&c.hash(1)), Some(supplier));
}

#[test]
fn rule5_the_supplier_can_change_its_address_after_the_wait() {
    let c = Company::new();
    let old = c.supplier(1);
    let new = Address::generate(&c.env);
    c.contract.request_change(&c.hash(1), &new, &old);
    c.env.ledger().set_timestamp(START + WAIT - 1);
    assert_refused!(c.contract.try_apply_change(&c.hash(1)), Error::TooEarly);
    c.pay_one(c.line(10, 1, 1, 5));
    assert_eq!(c.balance(&old), 5);
    c.env.ledger().set_timestamp(START + WAIT);
    c.contract.apply_change(&c.hash(1));
    c.pay_one(c.line(11, 1, 1, 7));
    assert_eq!((c.balance(&old), c.balance(&new)), (5, 7));
    assert_refused!(c.contract.try_apply_change(&c.hash(1)), Error::NoChange);
}

#[test]
fn rule5_without_the_supplier_two_approvers_are_needed() {
    let c = Company::new();
    c.supplier(1);
    let new = Address::generate(&c.env);
    let other = Address::generate(&c.env);
    let request = |new: &Address, by: &Address| c.contract.try_request_change(&c.hash(1), new, by);
    assert!(request(&new, &c.alice).is_ok());
    assert_refused!(request(&new, &c.alice), Error::SamePerson);
    assert_refused!(request(&other, &c.bob), Error::ChangePending);
    assert_refused!(request(&new, &other), Error::NotApprover);
    // One approver never starts the wait.
    c.env.ledger().set_timestamp(START + 10 * WAIT);
    assert_refused!(c.contract.try_apply_change(&c.hash(1)), Error::TooEarly);
    assert!(request(&new, &c.bob).is_ok());
    assert_refused!(c.contract.try_apply_change(&c.hash(1)), Error::TooEarly);
    assert_refused!(request(&other, &c.carol), Error::ChangePending);
    c.env.ledger().set_timestamp(START + 11 * WAIT);
    c.contract.apply_change(&c.hash(1));
    assert_eq!(c.contract.payee(&c.hash(1)), Some(new));
}

#[test]
fn rule5_a_wrong_change_can_be_stopped() {
    let c = Company::new();
    let old = c.supplier(1);
    let thief = Address::generate(&c.env);
    for by in [&c.carol, &old] {
        c.contract.request_change(&c.hash(1), &thief, &old);
        assert_refused!(
            c.contract.try_cancel_change(&c.hash(1), &thief),
            Error::NotApprover
        );
        c.contract.cancel_change(&c.hash(1), by);
        c.env.ledger().set_timestamp(START + 10 * WAIT);
        assert_refused!(c.contract.try_apply_change(&c.hash(1)), Error::NoChange);
    }
    assert_refused!(
        c.contract.try_cancel_change(&c.hash(1), &old),
        Error::NoChange
    );
    assert_eq!(c.contract.payee(&c.hash(1)), Some(old));
}

#[test]
fn rule5_a_change_to_a_useless_address_is_refused() {
    let c = Company::new();
    let old = c.supplier(1);
    for new in [&old, &c.contract.address] {
        assert_refused!(
            c.contract.try_request_change(&c.hash(1), new, &old),
            Error::BadAddress
        );
    }
    let new = Address::generate(&c.env);
    assert_refused!(
        c.contract.try_request_change(&c.hash(2), &new, &c.alice),
        Error::NotLinked
    );
}

#[test]
fn rule5_an_approval_does_not_follow_a_changed_address() {
    let c = Company::new();
    let old = c.supplier(1);
    let new = Address::generate(&c.env);
    let (root, lines) = c.approved(std::vec![c.line(10, 1, 1, 5)]);
    c.contract.request_change(&c.hash(1), &new, &old);
    c.env.ledger().set_timestamp(START + WAIT);
    c.contract.apply_change(&c.hash(1));
    assert_refused!(c.contract.try_pay(&root, &lines), Error::LineNotInBatch);
}

/// A contract wallet and the key that controls it.
struct Wallet {
    address: Address,
    key: SigningKey,
}

impl Wallet {
    fn new(env: &Env, seed: u8) -> Self {
        let key = SigningKey::from_bytes(&[seed; 32]);
        let owner = BytesN::from_array(env, key.verifying_key().as_bytes());
        Wallet {
            address: env.register(TestWallet, (owner,)),
            key,
        }
    }

    /// Signs one contract call the way a real wallet does, using `key`.
    fn sign(
        &self,
        c: &Company,
        name: &str,
        args: Vec<Val>,
        key: &SigningKey,
    ) -> SorobanAuthorizationEntry {
        let args: StdVec<ScVal> = args
            .iter()
            .map(|v| ScVal::try_from_val(&c.env, &v).unwrap())
            .collect();
        let invocation = SorobanAuthorizedInvocation {
            function: SorobanAuthorizedFunction::ContractFn(InvokeContractArgs {
                contract_address: (&c.contract.address).into(),
                function_name: name.try_into().unwrap(),
                args: args.try_into().unwrap(),
            }),
            sub_invocations: VecM::default(),
        };
        let nonce = 7;
        let signature_expiration_ledger = c.env.ledger().sequence() + 100;
        let preimage = HashIdPreimage::SorobanAuthorization(HashIdPreimageSorobanAuthorization {
            network_id: xdr::Hash(c.env.ledger().network_id().to_array()),
            nonce,
            signature_expiration_ledger,
            invocation: invocation.clone(),
        });
        let bytes = preimage.to_xdr(Limits::none()).unwrap();
        let payload = c
            .env
            .crypto()
            .sha256(&soroban_sdk::Bytes::from_slice(&c.env, &bytes));
        let signature = key.sign(&payload.to_array()).to_bytes();
        SorobanAuthorizationEntry {
            credentials: SorobanCredentials::Address(SorobanAddressCredentials {
                address: (&self.address).into(),
                nonce,
                signature_expiration_ledger,
                signature: ScVal::Bytes(signature.to_vec().try_into().unwrap()),
            }),
            root_invocation: invocation,
        }
    }
}

#[test]
fn rule5_a_payee_can_be_a_contract_wallet() {
    let mut c = Company::new();
    // Real signatures: the approver and the supplier are both contract wallets.
    let approver = Wallet::new(&c.env, 1);
    let supplier = Wallet::new(&c.env, 2);
    let id = c.env.register(
        BankFile,
        (
            vec![&c.env, approver.address.clone(), c.alice.clone()],
            c.token.address.clone(),
            LIMIT,
            WAIT,
        ),
    );
    StellarAssetClient::new(&c.env, &c.token.address).mint(&id, &FUNDS);
    c.contract = BankFileClient::new(&c.env, &id);

    let payee_hash = c.hash(1);
    let args: Vec<Val> = (&payee_hash, &supplier.address, &approver.address).into_val(&c.env);
    let sign = |wallet: &Wallet, key| wallet.sign(&c, "link_payee", args.clone(), key);
    let by_approver = sign(&approver, &approver.key);
    let link = || {
        c.contract
            .try_link_payee(&payee_hash, &supplier.address, &approver.address)
    };

    // No signature from the wallet, then one made with a wrong key.
    c.env.set_auths(core::slice::from_ref(&by_approver));
    assert!(link().is_err());
    c.env
        .set_auths(&[by_approver.clone(), sign(&supplier, &approver.key)]);
    assert!(link().is_err());
    assert_eq!(c.contract.payee(&payee_hash), None);

    // The wallet's own __check_auth accepts its real key.
    c.env
        .set_auths(&[by_approver, sign(&supplier, &supplier.key)]);
    assert!(link().is_ok());
    assert_eq!(
        c.contract.payee(&payee_hash),
        Some(supplier.address.clone())
    );

    c.env.mock_all_auths();
    c.pay_one(c.line(10, 1, 1, 300));
    assert_eq!(c.balance(&supplier.address), 300);
}

// ---- Rule 6: nothing readable on chain ----

#[test]
fn rule6_events_and_records_hold_only_hashes_and_numbers() {
    let c = Company::new();
    c.supplier(1);
    let (root, lines) = c.approved(std::vec![c.line(10, 1, 1, 300)]);
    c.contract.pay(&root, &lines);
    let events = c.env.events().all().filter_by_contract(&c.contract.address);
    let expected = crate::Payment {
        payee_hash: c.hash(1),
        keys: vec![&c.env, c.hash(10)],
        seq: 1,
        amount: 300,
    };
    assert_eq!(
        events,
        std::vec![expected.to_xdr(&c.env, &c.contract.address)]
    );
}

// ---- Rule 7: expiry, cancel, pause ----

#[test]
fn rule7_an_expired_batch_is_refused_until_approved_again() {
    let c = Company::new();
    let supplier = c.supplier(1);
    let (root, lines) = c.approved(std::vec![c.line(10, 1, 1, 5), c.line(11, 1, 1, 6)]);
    let first = vec![&c.env, lines.get(0).unwrap()];
    let second = vec![&c.env, lines.get(1).unwrap()];
    c.env.ledger().set_timestamp(EXPIRES - 1);
    c.contract.pay(&root, &first);
    c.env.ledger().set_timestamp(EXPIRES);
    assert_refused!(c.contract.try_pay(&root, &second), Error::BatchExpired);
    c.contract.approve(&root, &11, &2, &(EXPIRES + 60), &c.bob);
    assert_refused!(c.contract.try_pay(&root, &first), Error::AlreadyPaid);
    c.contract.pay(&root, &second);
    assert_eq!(c.balance(&supplier), 11);
}

#[test]
fn rule7_an_expired_approval_does_not_count_as_the_first_of_two() {
    let c = Company::new();
    c.supplier(1);
    let total = LIMIT + 1;
    let (root, lines) = c.approved(std::vec![c.line(10, 1, 1, total)]);
    c.env.ledger().set_timestamp(EXPIRES);
    c.contract
        .approve(&root, &total, &1, &(EXPIRES + 60), &c.bob);
    assert_refused!(
        c.contract.try_pay(&root, &lines),
        Error::SecondApprovalNeeded
    );
}

#[test]
fn rule7_an_approval_must_expire_within_thirty_days() {
    let c = Company::new();
    let approve = |expires: u64| {
        c.contract
            .try_approve(&c.hash(99), &5, &1, &expires, &c.alice)
    };
    for expires in [0, START, START + MAX_APPROVAL_TIME + 1, u64::MAX] {
        assert_refused!(approve(expires), Error::BadExpiry);
    }
    assert!(approve(START + MAX_APPROVAL_TIME).is_ok());
}

#[test]
fn rule7_a_cancelled_batch_is_refused() {
    let c = Company::new();
    c.supplier(1);
    let (root, lines) = c.approved(std::vec![c.line(10, 1, 1, 5)]);
    let stranger = Address::generate(&c.env);
    assert_refused!(c.contract.try_cancel(&root, &stranger), Error::NotApprover);
    c.contract.cancel(&root, &c.bob);
    assert_refused!(c.contract.try_pay(&root, &lines), Error::BatchCancelled);
    assert_refused!(c.contract.try_cancel(&root, &c.bob), Error::BatchCancelled);
    assert_refused!(
        c.contract.try_cancel(&c.hash(99), &c.bob),
        Error::BatchNotFound
    );
}

#[test]
fn rule7_one_approver_pauses_and_two_resume() {
    let c = Company::new();
    let supplier = c.supplier(1);
    let (root, lines) = c.approved(std::vec![c.line(10, 1, 1, 5)]);
    assert_refused!(c.contract.try_resume(&c.alice), Error::NotPaused);
    assert_refused!(c.contract.try_pause(&supplier), Error::NotApprover);
    c.contract.pause(&c.alice);

    let new = Address::generate(&c.env);
    let key = c.hash(1);
    assert_refused!(c.contract.try_pay(&root, &lines), Error::Paused);
    assert_refused!(
        c.contract.try_approve(&root, &5, &1, &EXPIRES, &c.bob),
        Error::Paused
    );
    assert_refused!(
        c.contract.try_approve_repeat(&key, &2, &5, &key, &c.bob),
        Error::Paused
    );
    assert_refused!(
        c.contract.try_link_payee(&c.hash(2), &new, &c.bob),
        Error::Paused
    );
    assert_refused!(
        c.contract.try_request_change(&key, &new, &supplier),
        Error::Paused
    );
    assert_refused!(c.contract.try_apply_change(&key), Error::Paused);

    assert!(!c.contract.resume(&c.alice));
    assert_refused!(c.contract.try_resume(&c.alice), Error::SamePerson);
    assert_refused!(c.contract.try_resume(&supplier), Error::NotApprover);
    // A new pause throws the first vote away.
    c.contract.pause(&c.carol);
    assert!(!c.contract.resume(&c.bob));
    assert_refused!(c.contract.try_pay(&root, &lines), Error::Paused);
    assert!(c.contract.resume(&c.alice));
    c.contract.pay(&root, &lines);
    assert_eq!(c.balance(&supplier), 5);
}

// ---- Rule 8: the chain remembers what was paid ----

#[test]
fn rule8_a_half_paid_batch_can_be_finished_by_anyone() {
    let c = Company::new();
    let supplier = c.supplier(1);
    let (root, lines) = c.approved((10..15).map(|k| c.line(k, 1, 1, 5)).collect());
    c.contract.pay(&root, &lines.slice(0..2));
    // The server lost its records. It asks the chain which lines are unpaid.
    let mut unpaid = Vec::new(&c.env);
    for line in lines.iter() {
        if c.contract.paid(&line.keys.get(0).unwrap()).last_seq < line.seq {
            unpaid.push_back(line);
        }
    }
    assert_eq!(unpaid.len(), 3);
    assert_refused!(c.contract.try_pay(&root, &lines), Error::AlreadyPaid);
    c.env.set_auths(&[]); // nobody signs
    c.contract.pay(&root, &unpaid);
    assert_eq!(c.balance(&supplier), 25);
    let batch = c.contract.batch(&root).unwrap();
    assert_eq!((batch.paid_total, batch.paid_count), (25, 5));
}

#[test]
fn rule8_paid_records_get_the_longest_life() {
    let c = Company::new();
    c.supplier(1);
    c.pay_one(c.line(10, 1, 1, 5));
    let key = DataKey::Paid(c.hash(10));
    c.env.as_contract(&c.contract.address, || {
        let storage = c.env.storage();
        assert_eq!(storage.persistent().get_ttl(&key), storage.max_ttl());
        // Temporary entries can be deleted, so a paid record must not be one.
        assert!(!storage.temporary().has(&key));
    });
}

#[test]
fn rule8_the_code_gets_thirty_days_because_its_rent_is_high() {
    let c = Company::new();
    let ttl = || {
        c.env
            .as_contract(&c.contract.address, || c.env.storage().instance().get_ttl())
    };
    assert_eq!(ttl(), CODE_LIFE);
    let days = |n: u32| n * CODE_LIFE / 30;
    c.env.ledger().set_sequence_number(days(2));
    c.supplier(1);
    assert_eq!(ttl(), CODE_LIFE);
}

#[test]
fn rule8_an_archived_paid_record_still_stops_a_second_payment() {
    let c = Company::new();
    let supplier = c.supplier(1);
    let (root, lines) = c.approved(std::vec![c.line(10, 1, 1, 5)]);
    c.contract.pay(&root, &lines);
    let max = c
        .env
        .as_contract(&c.contract.address, || c.env.storage().max_ttl());
    // Far past the life of every entry.
    c.env
        .ledger()
        .set_sequence_number(c.env.ledger().sequence() + 3 * max);
    // A read normally writes nothing. Here it has to restore two entries, the
    // settings and the record: the record is archived, not missing.
    assert_eq!(c.contract.paid(&c.hash(10)).total, 5);
    assert_eq!(c.env.cost_estimate().resources().write_entries, 2);
    assert_refused!(c.contract.try_pay(&root, &lines), Error::AlreadyPaid);
    let (root, lines) = c.approved(std::vec![c.line(10, 1, 1, 6)]);
    assert_refused!(c.contract.try_pay(&root, &lines), Error::AlreadyPaid);
    assert_eq!(c.balance(&supplier), 5);
}

#[test]
fn rule8_a_payee_in_use_is_kept_alive() {
    let c = Company::new();
    c.supplier(1);
    let key = DataKey::Payee(c.hash(1));
    let ttl = || {
        c.env.as_contract(&c.contract.address, || {
            let storage = c.env.storage();
            (storage.persistent().get_ttl(&key), storage.max_ttl())
        })
    };
    let (_, max) = ttl();
    c.env
        .ledger()
        .set_sequence_number(c.env.ledger().sequence() + max / 2 + 2);
    assert!(ttl().0 < max / 2);
    c.pay_one(c.line(10, 1, 1, 5));
    assert_eq!(ttl().0, max);
}

/// Prints what a call with 25 lines to 25 suppliers uses.
#[test]
fn twenty_five_lines_in_one_call() {
    let c = Company::new();
    let suppliers: StdVec<Address> = (1..=25).map(|n| c.supplier(n)).collect();
    let (root, lines) = c.approved((1..=25).map(|n| c.line(100 + n, 1, n, 10)).collect());
    c.env.cost_estimate().disable_resource_limits();
    c.contract.pay(&root, &lines);
    std::println!("{:?}", c.env.cost_estimate().resources());
    assert!(suppliers.iter().all(|s| c.balance(s) == 10));
}
