//! Replacing approvers, and what the approvals of a removed person are still worth: nothing.

use super::*;

#[test]
fn approvers_can_be_added_replaced_and_removed() {
    let c = Company::new();
    let [dave, erin] = [(); 2].map(|_| Address::generate(&c.env));
    c.change_approvers(None, Some(&dave));
    assert_eq!(
        c.approvers(),
        [&c.alice, &c.bob, &c.carol, &dave].map(Address::clone)
    );
    c.change_approvers(Some(&c.carol), Some(&erin));
    assert_eq!(
        c.approvers(),
        [&c.alice, &c.bob, &dave, &erin].map(Address::clone)
    );
    c.change_approvers(Some(&dave), None);
    assert_eq!(c.approvers(), [&c.alice, &c.bob, &erin].map(Address::clone));
    assert_eq!(c.contract.approver_change(&Some(dave), &None), None);
}

#[test]
fn approvers_change_only_after_two_requests_and_the_wait() {
    let c = Company::new();
    let dave = Address::generate(&c.env);
    let (remove, add) = (Some(c.carol.clone()), Some(with_page(&dave)));
    let request = |who: &Address| c.contract.try_request_approver_change(&remove, &add, who);
    let apply = || c.contract.try_apply_approver_change(&remove, &add);
    assert_refused!(apply(), Error::NoChange);
    assert_refused!(request(&dave), Error::NotApprover);
    assert!(request(&c.alice).is_ok());
    assert_refused!(request(&c.alice), Error::SamePerson);
    c.env.ledger().set_timestamp(START + 10 * WAIT);
    assert_refused!(apply(), Error::TooEarly);
    assert!(request(&c.bob).is_ok());
    assert_refused!(request(&c.carol), Error::ChangePending);
    c.env.ledger().set_timestamp(START + 11 * WAIT - 1);
    assert_refused!(apply(), Error::TooEarly);
    c.env.ledger().set_timestamp(START + 11 * WAIT);
    // The new approver has to sign.
    c.env.set_auths(&[]);
    assert!(apply().is_err());
    c.env.mock_all_auths();
    assert!(apply().is_ok());
    let signers: StdVec<Address> = c.env.auths().into_iter().map(|(who, _)| who).collect();
    assert_eq!(signers, [dave.clone(), page_of(&dave)]);
    assert_refused!(apply(), Error::NoChange);
}

#[test]
fn approvers_are_never_fewer_than_two() {
    let c = Company::new();
    // Both changes are fine when they are asked for. The second is not when used.
    let last = Some(c.bob.clone());
    for who in [&c.alice, &c.bob] {
        c.contract.request_approver_change(&last, &None, who);
    }
    c.change_approvers(Some(&c.carol), None);
    assert_refused!(
        c.contract.try_apply_approver_change(&last, &None),
        Error::TooFewApprovers
    );
    assert_refused!(
        c.contract
            .try_request_approver_change(&Some(c.alice.clone()), &None, &c.bob),
        Error::TooFewApprovers
    );
    // With two left, one can still be replaced.
    let dave = Address::generate(&c.env);
    c.change_approvers(Some(&c.bob), Some(&dave));
    assert_eq!(c.approvers(), [c.alice.clone(), dave]);
}

#[test]
fn approvers_useless_changes_are_refused() {
    let c = Company::new();
    let dave = Address::generate(&c.env);
    let request = |remove: Option<&Address>, add: Option<&Address>| {
        c.contract
            .try_request_approver_change(&remove.cloned(), &add.map(with_page), &c.alice)
    };
    assert_refused!(request(None, None), Error::BadAddress);
    assert_refused!(request(None, Some(&c.bob)), Error::BadAddress);
    assert_refused!(request(Some(&c.bob), Some(&c.bob)), Error::BadAddress);
    assert_refused!(request(Some(&dave), None), Error::NotApprover);
    // A removed address stays out, or its old approvals would count again.
    c.change_approvers(Some(&c.carol), Some(&dave));
    assert_refused!(request(None, Some(&c.carol)), Error::BadAddress);
}

#[test]
fn approvers_can_go_on_in_another_browser() {
    let c = Company::new();
    c.supplier(1);
    let (root, lines) = c.approved_by(&c.carol, 10, LIMIT + 1);
    let elsewhere = Person {
        address: c.carol.clone(),
        page: Address::generate(&c.env),
    };
    let (remove, add) = (Some(c.carol.clone()), Some(elsewhere.clone()));
    for who in [&c.alice, &c.bob] {
        c.contract.request_approver_change(&remove, &add, who);
    }
    c.env.ledger().set_timestamp(START + WAIT);
    c.contract.apply_approver_change(&remove, &add);
    assert!(c.contract.config().people.contains(&elsewhere));
    // The same person, so what she signed before still counts.
    c.again(&root, &c.bob);
    c.contract.pay(&root, &lines);
}

#[test]
fn approvers_a_wrong_change_can_be_stopped_but_not_by_the_one_to_be_removed() {
    let c = Company::new();
    let remove = Some(c.carol.clone());
    let cancel = |who: &Address| c.contract.try_cancel_approver_change(&remove, &None, who);
    assert_refused!(cancel(&c.alice), Error::NoChange);
    c.agreed(Some(&c.carol), None);
    assert_refused!(cancel(&c.carol), Error::SamePerson);
    assert_refused!(cancel(&Address::generate(&c.env)), Error::NotApprover);
    assert!(cancel(&c.bob).is_ok());
    assert_refused!(
        c.contract.try_apply_approver_change(&remove, &None),
        Error::NoChange
    );
}

#[test]
fn approvers_a_stolen_key_cannot_prevent_its_removal() {
    let c = Company::new();
    let (thief, none) = (&c.carol, None::<Address>);
    let friend = Some(with_page(&Address::generate(&c.env)));
    c.contract.pause(thief);
    c.contract.request_approver_change(&none, &friend, thief);
    c.change_approvers(Some(thief), None);
    assert_refused!(c.contract.try_pause(thief), Error::NotApprover);
    // What the thief asked for no longer counts as the first of two.
    c.contract.request_approver_change(&none, &friend, &c.alice);
    c.env.ledger().set_timestamp(START + 10 * WAIT);
    assert_refused!(
        c.contract.try_apply_approver_change(&none, &friend),
        Error::TooEarly
    );
    assert!(!c.contract.resume(&c.alice));
    assert!(c.contract.resume(&c.bob));
}

#[test]
fn removed_one_of_two_approvals_no_longer_counts() {
    let c = Company::new();
    let supplier = c.supplier(1);
    let total = LIMIT + 1;
    // Carol as the first of the two, then as the second.
    let (first, first_lines) = c.approved_by(&c.carol, 10, total);
    c.again(&first, &c.bob);
    let (second, second_lines) = c.approved_by(&c.bob, 11, total);
    c.again(&second, &c.carol);
    c.change_approvers(Some(&c.carol), None);
    for (root, lines) in [(first, first_lines), (second, second_lines)] {
        let before = c.balance(&supplier);
        assert_refused!(
            c.contract.try_pay(&root, &lines),
            Error::SecondApprovalNeeded
        );
        let b = c.contract.batch(&root).unwrap();
        let approve = |who| {
            c.contract
                .try_approve(&root, &total, &1, &b.expires, who, &c.later())
        };
        assert_refused!(approve(&c.bob), Error::SamePerson);
        assert!(approve(&c.alice).is_ok());
        assert_refused!(approve(&c.alice), Error::SamePerson);
        c.contract.pay(&root, &lines);
        assert_eq!(c.balance(&supplier), before + total);
    }
}

#[test]
fn removed_a_batch_approved_only_by_them_starts_again() {
    let c = Company::new();
    let supplier = c.supplier(1);
    let (root, lines) = c.approved_by(&c.carol, 10, 600);
    c.change_approvers(Some(&c.carol), None);
    assert_refused!(
        c.contract.try_pay(&root, &lines),
        Error::SecondApprovalNeeded
    );
    // It counts again, like any new batch. 400 are left, so it needs two now.
    c.again(&root, &c.alice);
    assert_refused!(
        c.contract.try_pay(&root, &lines),
        Error::SecondApprovalNeeded
    );
    c.again(&root, &c.bob);
    c.contract.pay(&root, &lines);
    assert_eq!(c.balance(&supplier), 600);
}

#[test]
fn removed_the_rest_of_a_half_paid_batch_stops_too() {
    let c = Company::new();
    let supplier = c.supplier(1);
    let mut lines = std::vec![c.line(10, 1, 1, 600), c.line(11, 1, 1, 600)];
    let root = c.seal(&mut lines);
    let lines = Vec::from_slice(&c.env, &lines);
    for who in [&c.alice, &c.carol] {
        c.contract
            .approve(&root, &1_200, &2, &EXPIRES, who, &c.later());
    }
    c.contract.pay(&root, &lines.slice(0..1));
    c.change_approvers(Some(&c.carol), None);
    let rest = lines.slice(1..2);
    assert_refused!(
        c.contract.try_pay(&root, &rest),
        Error::SecondApprovalNeeded
    );
    c.again(&root, &c.bob);
    c.contract.pay(&root, &rest);
    assert_eq!(c.balance(&supplier), 1_200);
}

#[test]
fn removed_their_permission_to_pay_again_stops_counting() {
    let c = Company::new();
    c.supplier(1);
    c.pay_one(c.line(10, 1, 1, 5));
    let allow = |who: &Address| {
        c.contract
            .approve_repeat(&c.hash(10), &2, &7, &c.hash(1), who)
    };
    let (root, lines) = c.approved(std::vec![c.line(10, 2, 1, 7)]);
    allow(&c.carol);
    c.change_approvers(Some(&c.carol), None);
    assert_refused!(c.contract.try_pay(&root, &lines), Error::RepeatNotApproved);
    allow(&c.bob);
    c.contract.pay(&root, &lines);
}

#[test]
fn removed_one_person_cannot_become_both_approver_and_repeater() {
    let c = Company::new();
    c.supplier(1);
    c.pay_one(c.line(10, 1, 1, 5));
    c.contract
        .approve_repeat(&c.hash(10), &2, &7, &c.hash(1), &c.bob);
    let line = std::vec![c.line(10, 2, 1, 7)];
    let root = c.contract.line_hash(&line[0]);
    for who in [&c.carol, &c.bob] {
        c.contract.approve(&root, &7, &1, &EXPIRES, who, &c.later());
    }
    c.change_approvers(Some(&c.carol), None);
    // Only Bob is left of the three signatures.
    let lines = Vec::from_slice(&c.env, &line);
    assert_refused!(c.contract.try_pay(&root, &lines), Error::RepeatNotApproved);
}

#[test]
fn removed_their_word_for_a_new_address_stops_counting() {
    let c = Company::new();
    let old = c.supplier(1);
    c.link(1, &Address::generate(&c.env), &c.carol);
    c.change_approvers(Some(&c.carol), None);
    assert_refused!(c.contract.try_apply_change(&c.hash(1)), Error::NotApprover);
    assert_eq!(c.contract.payee(&c.hash(1)), Some(old));
}

#[test]
fn removed_their_request_to_change_the_approvers_stops_counting() {
    let c = Company::new();
    let friend = Some(with_page(&Address::generate(&c.env)));
    for who in [&c.carol, &c.alice] {
        c.contract.request_approver_change(&None, &friend, who);
    }
    c.change_approvers(Some(&c.carol), None);
    assert_refused!(
        c.contract.try_apply_approver_change(&None, &friend),
        Error::NotApprover
    );
}

#[test]
fn removed_their_vote_to_resume_stops_counting() {
    let c = Company::new();
    c.contract.pause(&c.alice);
    assert!(!c.contract.resume(&c.carol));
    c.change_approvers(Some(&c.carol), None);
    assert!(!c.contract.resume(&c.alice));
    assert!(c.contract.config().paused);
    assert!(c.contract.resume(&c.bob));
}
