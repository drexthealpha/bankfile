//! Rule 5: money goes only where the supplier and the company agreed.

use super::*;

#[test]
fn rule5_an_unlinked_payee_is_refused() {
    let c = Company::new();
    let supplier = Address::generate(&c.env);
    let line = c.line(10, 1, 1, 5);
    let root = merkle::leaf(&c.env, &line, &supplier, &c.token.address);
    c.contract
        .approve(&root, &5, &1, &EXPIRES, &c.alice, &c.later());
    let lines = vec![&c.env, line];
    assert_refused!(c.contract.try_pay(&root, &lines), Error::NotLinked);
    c.link(1, &supplier, &c.bob);
    c.contract.pay(&root, &lines);
    assert_eq!(c.balance(&supplier), 5);
}

#[test]
fn rule5_nobody_is_let_in_without_the_code_of_who_ordered() {
    let c = Company::new();
    let supplier = Address::generate(&c.env);
    let thief = Address::generate(&c.env);
    let link =
        |address: &Address, signature| c.contract.try_link_payee(&c.hash(1), address, &signature);
    // The server, an approver and the thief together, without anybody who ordered.
    assert_refused!(link(&thief, c.coded(CODE, 1, &thief)), Error::NotVouched);
    c.vouch(1, &c.carol);
    assert_eq!(c.contract.vouched(&c.hash(1)).unwrap().by, c.carol);
    // Another code, the code for another supplier, and a signature that the supplier made for its own address.
    assert!(link(&thief, c.coded(CODE + 1, 1, &thief)).is_err());
    assert!(link(&thief, c.coded(CODE, 2, &thief)).is_err());
    assert!(link(&thief, c.coded(CODE, 1, &supplier)).is_err());
    assert_eq!(c.contract.payee(&c.hash(1)), None);
    assert!(link(&supplier, c.coded(CODE, 1, &supplier)).is_ok());
    assert_eq!(c.env.auths()[0].0, supplier);
    assert_eq!(c.contract.payee(&c.hash(1)), Some(supplier));
    // The code works once.
    assert_refused!(link(&thief, c.coded(CODE, 1, &thief)), Error::NotVouched);
}

#[test]
fn rule5_only_the_company_s_people_vouch() {
    let c = Company::new();
    let stranger = Address::generate(&c.env);
    let vouch = |who: &Address| c.contract.try_vouch(&c.hash(1), &c.hash(9), who);
    assert_refused!(vouch(&stranger), Error::NotApprover);
    assert!(vouch(&c.alice).is_ok());
    let signers: StdVec<Address> = c.env.auths().into_iter().map(|(who, _)| who).collect();
    assert_eq!(signers, [c.alice.clone(), page_of(&c.alice)]);
    // A colleague without a wallet may vouch, and nothing else.
    let colleague = Address::generate(&c.env);
    let person = Person {
        address: colleague.clone(),
        page: colleague.clone(),
    };
    for who in [&c.alice, &c.bob] {
        c.contract
            .request_approver_change(&None, &Some(person.clone()), who);
    }
    c.env.ledger().set_timestamp(START + WAIT);
    c.contract.apply_approver_change(&None, &Some(person));
    assert!(vouch(&colleague).is_ok());
    assert_refused!(c.contract.try_pause(&colleague), Error::NotApprover);
    let approve = c
        .contract
        .try_approve(&c.hash(5), &1, &1, &EXPIRES, &colleague, &c.later());
    assert_refused!(approve, Error::NotApprover);
}

#[test]
fn rule5_who_vouched_and_left_no_longer_counts() {
    let c = Company::new();
    let supplier = Address::generate(&c.env);
    c.vouch(1, &c.carol);
    c.change_approvers(Some(&c.carol), None);
    let signature = c.coded(CODE, 1, &supplier);
    assert_refused!(
        c.contract.try_link_payee(&c.hash(1), &supplier, &signature),
        Error::NotApprover
    );
}

/// Pays `amount` of 1 to supplier 1 on the approval of `people`.
fn try_pay_on(c: &Company, key: u8, people: &[&Address]) -> Result<(), Error> {
    let lines = vec![&c.env, c.line(key, 1, 1, 1)];
    let root = c.contract.line_hash(&lines.first_unchecked());
    let expires = c.env.ledger().timestamp() + 3600;
    for who in people {
        c.contract.approve(&root, &1, &1, &expires, who, &c.later());
    }
    match c.contract.try_pay(&root, &lines) {
        Ok(_) => Ok(()),
        Err(error) => Err(error.unwrap()),
    }
}

const ONLY_LINKER: Result<(), Error> = Err(Error::OnlyLinkerApproved);

#[test]
fn linker_cannot_pay_their_own_supplier_alone() {
    let c = Company::new();
    let own_wallet = c.supplier(1);
    assert_eq!(c.contract.linked_by(&c.hash(1)), Some(c.carol.clone()));
    assert_eq!(c.contract.linked_by(&c.hash(2)), None);
    assert_eq!(try_pay_on(&c, 10, &[&c.carol]), ONLY_LINKER);
    assert_eq!(c.balance(&own_wallet), 0);
    assert_eq!(c.contract.paid(&c.hash(10)).count, 0);
    // A second person makes it valid, before or after. So does another alone.
    let root = c.contract.line_hash(&c.line(10, 1, 1, 1));
    c.contract
        .approve(&root, &1, &1, &EXPIRES, &c.alice, &c.later());
    c.contract.pay(&root, &vec![&c.env, c.line(10, 1, 1, 1)]);
    assert_eq!(try_pay_on(&c, 11, &[&c.alice, &c.carol]), Ok(()));
    assert_eq!(try_pay_on(&c, 12, &[&c.bob]), Ok(()));
    assert_eq!(c.balance(&own_wallet), 3);
}

#[test]
fn linker_one_such_line_stops_the_whole_call() {
    let c = Company::new();
    let other = Address::generate(&c.env);
    c.link(2, &other, &c.alice);
    c.supplier(1);
    let mut lines = std::vec![c.line(10, 1, 2, 5), c.line(11, 1, 1, 5)];
    let root = c.seal(&mut lines);
    let lines = Vec::from_slice(&c.env, &lines);
    c.contract
        .approve(&root, &10, &2, &EXPIRES, &c.carol, &c.later());
    assert_refused!(c.contract.try_pay(&root, &lines), Error::OnlyLinkerApproved);
    assert_eq!(c.balance(&other), 0);
}

#[test]
fn linker_is_remembered_when_the_supplier_moves() {
    let c = Company::new();
    let own_wallet = c.supplier(1);
    let next_wallet = Address::generate(&c.env);
    c.contract.request_change(&c.hash(1), &next_wallet);
    assert_eq!(c.env.auths()[0].0, own_wallet);
    c.env.ledger().set_timestamp(START + WAIT);
    c.contract.apply_change(&c.hash(1));
    assert_eq!(c.contract.payee(&c.hash(1)), Some(next_wallet));
    assert_eq!(try_pay_on(&c, 10, &[&c.carol]), ONLY_LINKER);
    assert_eq!(try_pay_on(&c, 11, &[&c.alice]), Ok(()));
}

#[test]
fn linker_is_who_vouched_last() {
    let c = Company::new();
    c.supplier(1);
    c.supplier_of(1, &c.alice);
    c.env.ledger().set_timestamp(START + WAIT);
    c.contract.apply_change(&c.hash(1));
    assert_eq!(c.contract.linked_by(&c.hash(1)), Some(c.alice.clone()));
    assert_eq!(try_pay_on(&c, 10, &[&c.alice]), ONLY_LINKER);
    assert_eq!(try_pay_on(&c, 11, &[&c.carol]), Ok(()));
}

#[test]
fn linker_is_alone_again_when_the_other_approver_is_removed() {
    let c = Company::new();
    let supplier = Address::generate(&c.env);
    c.link(1, &supplier, &c.alice);
    let lines = vec![&c.env, c.line(10, 1, 1, 1)];
    let root = c.contract.line_hash(&lines.first_unchecked());
    for who in [&c.alice, &c.carol] {
        c.contract.approve(&root, &1, &1, &EXPIRES, who, &c.later());
    }
    c.change_approvers(Some(&c.carol), None);
    assert_refused!(c.contract.try_pay(&root, &lines), Error::OnlyLinkerApproved);
    c.contract
        .approve(&root, &1, &1, &EXPIRES, &c.bob, &c.later());
    c.contract.pay(&root, &lines);
}

#[test]
fn rule5_the_supplier_can_change_its_address_after_the_wait() {
    let c = Company::new();
    let old = c.supplier(1);
    let new = Address::generate(&c.env);
    c.contract.request_change(&c.hash(1), &new);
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
fn rule5_a_supplier_that_lost_its_wallet_needs_a_new_code_and_the_wait() {
    let c = Company::new();
    let old = c.supplier(1);
    let new = Address::generate(&c.env);
    let signature = c.coded(CODE, 1, &new);
    assert_refused!(
        c.contract.try_link_payee(&c.hash(1), &new, &signature),
        Error::NotVouched
    );
    c.link(1, &new, &c.bob);
    assert_eq!(c.contract.payee(&c.hash(1)), Some(old));
    c.env.ledger().set_timestamp(START + WAIT - 1);
    assert_refused!(c.contract.try_apply_change(&c.hash(1)), Error::TooEarly);
    // A second one cannot replace what waits.
    c.vouch(1, &c.carol);
    let other = Address::generate(&c.env);
    let signature = c.coded(CODE, 1, &other);
    assert_refused!(
        c.contract.try_link_payee(&c.hash(1), &other, &signature),
        Error::ChangePending
    );
    c.env.ledger().set_timestamp(START + WAIT);
    c.contract.apply_change(&c.hash(1));
    assert_eq!(c.contract.payee(&c.hash(1)), Some(new));
}

#[test]
fn rule5_a_wrong_change_can_be_stopped() {
    let c = Company::new();
    let old = c.supplier(1);
    let thief = Address::generate(&c.env);
    for by in [&c.carol, &old] {
        c.contract.request_change(&c.hash(1), &thief);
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
            c.contract.try_request_change(&c.hash(1), new),
            Error::BadAddress
        );
    }
    let new = Address::generate(&c.env);
    assert_refused!(
        c.contract.try_request_change(&c.hash(2), &new),
        Error::NotLinked
    );
}

#[test]
fn rule5_an_approval_does_not_follow_a_changed_address() {
    let c = Company::new();
    c.supplier(1);
    let new = Address::generate(&c.env);
    let (root, lines) = c.approved(std::vec![c.line(10, 1, 1, 5)]);
    c.contract.request_change(&c.hash(1), &new);
    c.env.ledger().set_timestamp(START + WAIT);
    c.contract.apply_change(&c.hash(1));
    assert_refused!(c.contract.try_pay(&root, &lines), Error::LineNotInBatch);
}

// ---- The company's own money ----

#[test]
fn the_company_takes_all_its_money_out_as_its_own_supplier() {
    let c = Company::new();
    let own = c.supplier(9); // the company's own wallet, let in like any supplier
    let (root, lines) = c.approved(std::vec![c.line(90, 1, 9, FUNDS)]);
    assert_refused!(
        c.contract.try_pay(&root, &lines),
        Error::SecondApprovalNeeded
    );
    c.contract
        .approve(&root, &FUNDS, &1, &EXPIRES, &c.bob, &c.later());
    c.contract.pay(&root, &lines);
    assert_eq!(
        (c.balance(&own), c.balance(&c.contract.address)),
        (FUNDS, 0)
    );
}
