//! Rules 6 to 8: nothing readable on the ledger, approvals end, payments can be stopped, and paid stays paid.

use super::*;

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

#[test]
fn the_money_carries_the_start_of_the_bills_hash_and_reaches_the_supplier() {
    let c = Company::new();
    let supplier = c.supplier(1);
    let (root, lines) = c.approved(std::vec![c.line(10, 1, 1, 300)]);
    c.contract.pay(&root, &lines);
    let events = c.env.events().all().filter_by_contract(&c.token.address);
    let [.., paid] = events.events() else {
        panic!("no transfer")
    };
    let bill = c.hash(10).to_array();
    let number = u64::from_be_bytes(bill[..8].try_into().unwrap());
    assert!(std::format!("{paid:?}").contains(&std::format!("U64({number})")));
    assert_eq!(c.token.balance(&supplier), 300);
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
    c.contract
        .approve(&root, &11, &2, &(EXPIRES + 60), &c.bob, &c.later());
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
        .approve(&root, &total, &1, &(EXPIRES + 60), &c.bob, &c.later());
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
            .try_approve(&c.hash(99), &5, &1, &expires, &c.alice, &c.later())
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
        c.contract
            .try_approve(&root, &5, &1, &EXPIRES, &c.bob, &c.later()),
        Error::Paused
    );
    assert_refused!(
        c.contract.try_approve_repeat(&key, &2, &5, &key, &c.bob),
        Error::Paused
    );
    assert_refused!(
        c.contract
            .try_link_payee(&c.hash(2), &new, &c.coded(CODE, 2, &new)),
        Error::Paused
    );
    assert_refused!(c.contract.try_request_change(&key, &new), Error::Paused);
    assert_refused!(c.contract.try_vouch(&key, &key, &c.bob), Error::Paused);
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
fn rule8_paid_records_are_never_temporary() {
    let c = Company::new();
    c.supplier(1);
    c.pay_one(c.line(10, 1, 1, 5));
    let key = DataKey::Paid(c.hash(10));
    c.env.as_contract(&c.contract.address, || {
        // Temporary entries can be deleted, so a paid record must not be one.
        assert!(!c.env.storage().temporary().has(&key));
        assert!(c.env.storage().persistent().has(&key));
    });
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

/// Prints what a call with 25 lines to 25 suppliers uses.
#[test]
fn twenty_five_lines_in_one_call() {
    let c = Company::new();
    let suppliers: StdVec<Address> = (1..=25).map(|n| c.supplier(n)).collect();
    let (root, lines) = c.approved((1..=25).map(|n| c.line(100 + n, 1, n, 10)).collect());
    c.env.cost_estimate().disable_resource_limits();
    // The test host's own bookkeeping runs out of budget here, although the
    // call uses about a tenth of it. run_testnet.py meets the real limits.
    c.env.cost_estimate().budget().reset_unlimited();
    c.contract.pay(&root, &lines);
    std::println!("{:?}", c.env.cost_estimate().resources());
    assert!(suppliers.iter().all(|s| c.balance(s) == 10));
}
