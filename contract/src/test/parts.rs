//! Paying with parts of an approved bill: what is set aside, who can pass it on, and when it is paid.

use super::*;

#[test]
fn a_bill_is_passed_on_once_and_then_pays_its_new_owner() {
    let c = Company::new();
    let supplier = c.supplier(1);
    let [owner, other] = [(); 2].map(|_| Address::generate(&c.env));
    let (root, lines) = c.approved(std::vec![c.line(10, 1, 1, 1500), c.line(11, 1, 1, 7)]);
    let (bill, rest) = (lines.get_unchecked(0), lines.get_unchecked(1));
    let sign = |line: &Line, to: &Address| c.contract.try_assign(&root, line, to, &line.amount);
    assert_eq!(sign(&bill, &owner), Err(Ok(Error::NothingToAssign))); // one of two approvals
    c.contract
        .approve(&root, &1507, &2, &EXPIRES, &c.bob, &c.later());
    assert_eq!(sign(&bill, &owner), Ok(Ok(supplier.clone())));
    // The supplier signed, and nobody else had to.
    assert_eq!(c.env.auths().len(), 1);
    assert_eq!(c.env.auths()[0].0, supplier);
    for to in [&owner, &other] {
        assert_eq!(sign(&bill, to), Err(Ok(Error::NothingToAssign)));
    }
    assert_eq!(c.contract.will_pay(&root, &bill), None);
    c.contract.pay(&root, &lines);
    assert_eq!((c.balance(&owner), c.balance(&supplier)), (1500, 7));
    assert_eq!(sign(&rest, &other), Err(Ok(Error::NothingToAssign))); // paid
}

#[test]
fn a_supplier_pays_several_debts_with_parts_of_one_bill() {
    let c = Company::new();
    let supplier = c.supplier(1);
    let [steel, paint, late, new] = [(); 4].map(|_| Address::generate(&c.env));
    let (root, lines) = c.approved(std::vec![c.line(10, 1, 1, 900), c.line(11, 1, 1, 7)]);
    let bill = lines.get_unchecked(0);
    let pay_with = |to: &Address, amount: i128| c.contract.try_assign(&root, &bill, to, &amount);
    for amount in [0, -1, 901] {
        assert_eq!(pay_with(&steel, amount), Err(Ok(Error::BadAmount)));
    }
    c.contract.offer(&root, &bill, &800);
    assert_eq!(pay_with(&steel, 300), Ok(Ok(supplier.clone())));
    // What is left cannot be asked for early any more, and no part is used twice.
    assert_eq!(c.contract.will_pay(&root, &bill), None);
    let early = c.contract.try_pay_early(&root, &bill, &800, &c.bob);
    assert_eq!(early, Err(Ok(Error::NothingToAssign)));
    assert_eq!(pay_with(&paint, 601), Err(Ok(Error::BadAmount)));
    // The supplier moves. The bill is agreed, so what is left still counts, for the supplier's new address,
    // which signs from now on.
    c.contract.request_change(&c.hash(1), &new);
    let now = c.env.ledger().timestamp();
    c.env.ledger().set_timestamp(now + WAIT);
    c.contract.apply_change(&c.hash(1));
    assert_eq!(pay_with(&paint, 250), Ok(Ok(new.clone())));
    assert_eq!(c.env.auths()[0].0, new);
    c.contract.pay(&root, &vec![&c.env, bill.clone()]);
    let has = [&steel, &paint, &new, &supplier].map(|who| c.balance(who));
    assert_eq!(has, [300, 250, 350, 0]);
    let paid = c.contract.paid(&c.hash(10));
    assert_eq!((paid.total, paid.count), (900, 1));
    assert_eq!(pay_with(&late, 1), Err(Ok(Error::NothingToAssign)));
}

#[test]
fn a_part_is_a_twentieth_of_the_bill_at_least_so_twenty_always_fit() {
    let c = Company::new();
    let supplier = c.supplier(1);
    let (root, lines) = c.approved(std::vec![c.line(10, 1, 1, 199)]);
    let bill = lines.get_unchecked(0);
    let most = MOST_PARTS as usize;
    let owners: StdVec<_> = (0..=most).map(|_| Address::generate(&c.env)).collect();
    let give = |n: usize, amount| {
        let done = c.contract.try_assign(&root, &bill, &owners[n], &amount);
        done.map(|_| ())
    };
    let small = Err(Ok(Error::PartTooSmall));
    assert_eq!(give(0, 9), small);
    assert!(give(0, 20).is_ok());
    // Nobody can cut a part into so many that the supplier cannot use the rest.
    let split = |amount| {
        let done = c
            .contract
            .try_pass_on(&bill.keys, &owners[0], &owners[1], &amount);
        done.map(|_| ())
    };
    assert_eq!(split(1), small);
    assert_eq!(split(19), small); // 1 would stay
    assert!(split(10).is_ok());
    for n in 2..most - 1 {
        assert!(give(n, 10).is_ok());
    }
    assert_eq!(give(most, 9), small); // this 9 stays the supplier's
    assert!(give(0, 9).is_ok()); // more for one who has a part
    c.contract.pay(&root, &lines);
    assert!(owners[1..most - 1]
        .iter()
        .all(|owner| c.balance(owner) == 10));
    assert_eq!((c.balance(&owners[0]), c.balance(&supplier)), (19, 0));
}

#[test]
fn parts_of_a_joined_bill_are_paid_once_and_only_together() {
    let c = Company::new();
    c.supplier(1);
    let owner = Address::generate(&c.env);
    let (root, lines) = c.approved(std::vec![c.joined_line(&[10, 11], 1, 500)]);
    c.contract
        .assign(&root, &lines.get_unchecked(0), &owner, &200);
    c.contract.cancel(&root, &c.bob);
    // One of its invoices alone would pay the part, and the other one would pay it again.
    let (alone, one) = c.approved(std::vec![c.line(10, 1, 1, 250)]);
    let paid = c.contract.try_pay(&alone, &one);
    assert_eq!(paid, Err(Ok(Error::AssignedApart)));
    c.again(&root, &c.bob);
    c.again(&root, &c.carol);
    c.contract.pay(&root, &lines);
    assert_eq!(c.balance(&owner), 200);
}

#[test]
fn an_invoice_passed_on_pays_its_new_owner_in_another_batch_too() {
    let c = Company::new();
    let supplier = c.supplier(1);
    let owner = Address::generate(&c.env);
    let (root, lines) = c.approved(std::vec![c.line(10, 1, 1, 300)]);
    c.contract.assign(
        &root,
        &lines.get_unchecked(0),
        &owner,
        &lines.get_unchecked(0).amount,
    );
    c.contract.cancel(&root, &c.bob);
    // Together with an invoice that is not signed over nobody could say who gets what.
    let (joined, both) = c.approved(std::vec![c.joined_line(&[10, 11], 1, 500)]);
    assert_eq!(
        c.contract.try_pay(&joined, &both),
        Err(Ok(Error::AssignedApart))
    );
    // For less than was promised it is not paid at all, so nobody gets out of the promise like that.
    let (less, small) = c.approved(std::vec![c.line(10, 1, 1, 1)]);
    let paid = c.contract.try_pay(&less, &small);
    assert_eq!(paid, Err(Ok(Error::BadAmount)));
    let (again, alone) = c.approved(std::vec![c.line(10, 1, 1, 310)]);
    c.again(&again, &c.bob);
    c.contract.pay(&again, &alone);
    assert_eq!((c.balance(&owner), c.balance(&supplier)), (300, 10));
}

#[test]
fn the_company_cannot_take_out_what_is_set_aside() {
    let c = Company::with(1000);
    let supplier = c.supplier(1);
    let itself = c.supplier(2);
    let owner = Address::generate(&c.env);
    let (root, lines) = c.approved(std::vec![c.line(10, 1, 1, 300)]);
    let bill = lines.get_unchecked(0);
    c.contract.assign(&root, &bill, &owner, &250);
    let aside = c.contract.set_aside(&c.hash(10)).unwrap();
    assert_eq!(aside.parts.get_unchecked(0).amount, 250);
    let out = |key: u8, amount: i128| {
        let (root, lines) = c.approved(std::vec![c.line(key, 1, 2, amount)]);
        c.again(&root, &c.bob);
        c.contract.try_pay(&root, &lines)
    };
    for (key, all) in [(20, 1000), (21, 751)] {
        assert_eq!(out(key, all), Err(Ok(Error::NotCovered)));
    }
    assert_eq!(out(22, 750), Ok(Ok(())));
    // Nor by paying another bill before its day.
    let (soon, other) = c.approved(std::vec![c.line(30, 1, 2, 100)]);
    c.contract.offer(&soon, &other.get_unchecked(0), &90);
    let early = c
        .contract
        .try_pay_early(&soon, &other.get_unchecked(0), &90, &c.bob);
    assert_eq!(early, Err(Ok(Error::NotCovered)));
    // The bill itself needs 50 more for the supplier. Then everybody is paid, and nothing is set aside.
    StellarAssetClient::new(&c.env, &c.token.address).mint(&c.contract.address, &50);
    c.contract.pay(&root, &lines);
    let has = [&owner, &supplier, &itself].map(|who| c.balance(who));
    assert_eq!(has, [250, 50, 750]);
    let aside = c.contract.set_aside(&c.hash(10)).unwrap();
    assert_eq!((aside.parts.len(), aside.sent), (0, 250));
    assert_eq!(c.contract.set_aside(&c.hash(20)), None);
}

#[test]
fn a_locked_bill_takes_no_part_that_the_company_has_no_money_for() {
    let c = Company::with(100);
    c.supplier(1);
    let owner = Address::generate(&c.env);
    let (root, lines) = c.approved(std::vec![c.line(10, 1, 1, 90), c.line(11, 1, 1, 90)]);
    let pay_with = |n: u32, amount: i128| {
        let bill = lines.get_unchecked(n);
        c.contract.try_assign(&root, &bill, &owner, &amount)
    };
    assert!(pay_with(0, 60).is_ok());
    assert_eq!(pay_with(1, 41), Err(Ok(Error::NotCovered)));
    assert!(pay_with(1, 30).is_ok());
    let bill = lines.get_unchecked(1);
    let waits = c.contract.try_assign_waiting(&root, &bill, &owner, &11);
    assert_eq!(waits, Err(Ok(Error::NotCovered)));
    assert_eq!(pay_with(1, 11), Err(Ok(Error::NotCovered)));
    assert!(pay_with(1, 10).is_ok());
    assert_eq!(c.contract.all_set_aside(), 100);
}

#[test]
fn one_customer_payment_locks_the_whole_chain_that_waited_for_it() {
    let c = Company::with(100);
    let supplier = c.supplier(1);
    let [ore, truck, mine] = [(); 3].map(|_| Address::generate(&c.env));
    let due = START + 500;
    let (root, bill) = part_of(&c, 900, due, &ore, 600);
    c.contract.assign_waiting(&root, &bill, &truck, &200);
    // Who wants money that is there is told that it is not.
    let now = c.contract.try_assign(&root, &bill, &truck, &50);
    assert_eq!(now, Err(Ok(Error::NotCovered)));
    c.contract.pass_on(&bill.keys, &ore, &mine, &250);
    let locked = || c.contract.set_aside(&c.hash(10)).unwrap().locked;
    let lock = || c.contract.try_lock(&root, &bill);
    assert!(!locked());
    assert_eq!(c.contract.all_set_aside(), 0);
    assert_eq!(lock(), Err(Ok(Error::NotCovered)));
    // The customer pays 700. Then anyone locks all 800 at once.
    let token = StellarAssetClient::new(&c.env, &c.token.address);
    token.mint(&c.contract.address, &700);
    assert_eq!(lock(), Ok(Ok(())));
    assert!(c.env.auths().is_empty());
    assert!(locked());
    assert_eq!(c.contract.all_set_aside(), 800);
    assert_eq!(lock(), Err(Ok(Error::NothingToAssign)));
    c.contract.cancel(&root, &c.bob);
    c.env.ledger().set_timestamp(due);
    for to in [&ore, &truck, &mine] {
        c.contract.pay_part(&bill.keys, to);
    }
    let has = [&ore, &truck, &mine, &supplier, &c.contract.address].map(|who| c.balance(who));
    assert_eq!(has, [350, 200, 250, 0, 0]);
}

#[test]
fn a_cancel_ends_parts_that_still_wait_for_their_money() {
    let c = Company::with(10);
    let supplier = c.supplier(1);
    let [owner, next] = [(); 2].map(|_| Address::generate(&c.env));
    let (root, bill) = part_of(&c, 100, 0, &owner, 60);
    let part = c.contract.try_pay_part(&bill.keys, &owner);
    assert_eq!(part, Err(Ok(Error::NotCovered)));
    c.contract.cancel(&root, &c.bob);
    StellarAssetClient::new(&c.env, &c.token.address).mint(&c.contract.address, &200);
    let refused = Err(Ok(Error::NothingToAssign));
    assert_eq!(c.contract.try_lock(&root, &bill), refused);
    let pass = c.contract.try_pass_on(&bill.keys, &owner, &next, &60);
    assert_eq!(pass, refused);
    // The same invoice in another batch pays its supplier alone, also joined with another one.
    c.pay_one(c.joined_line(&[10, 11], 1, 150));
    let has = [&owner, &supplier].map(|who| c.balance(who));
    assert_eq!((has, c.contract.all_set_aside()), ([0, 150], 0));
}

#[test]
fn parts_that_wait_are_paid_with_the_bill_and_kept_for_who_does_not_take_them() {
    let c = Company::with(10);
    let supplier = c.supplier(1);
    let [closed, owner] = [(); 2].map(|_| Address::generate(&c.env));
    let (root, bill) = part_of(&c, 100, 0, &closed, 60);
    c.contract.assign_waiting(&root, &bill, &owner, &10);
    let pay = || c.contract.try_pay(&root, &vec![&c.env, bill.clone()]);
    let token = StellarAssetClient::new(&c.env, &c.token.address);
    token.mint(&c.contract.address, &89);
    assert_eq!(pay(), Err(Ok(Error::NotCovered)));
    token.mint(&c.contract.address, &1);
    token.set_authorized(&closed, &false);
    assert_eq!(pay(), Ok(Ok(())));
    let has = [&closed, &owner, &supplier].map(|who| c.balance(who));
    assert_eq!((has, c.contract.all_set_aside()), ([0, 10, 30], 60));
    token.set_authorized(&closed, &true);
    c.contract.pay_part(&bill.keys, &closed);
    assert_eq!((c.balance(&closed), c.contract.all_set_aside()), (60, 0));
}

#[test]
fn parts_that_wait_need_every_approval_until_they_are_locked() {
    let c = Company::with(10);
    c.supplier(1);
    let owner = Address::generate(&c.env);
    let (root, bill) = part_of(&c, 1500, EXPIRES + 10, &owner, 600);
    StellarAssetClient::new(&c.env, &c.token.address).mint(&c.contract.address, &2000);
    let lock = || c.contract.try_lock(&root, &bill);
    c.contract.pause(&c.carol);
    assert_eq!(lock(), Err(Ok(Error::NothingToAssign)));
    c.contract.resume(&c.carol);
    c.contract.resume(&c.bob);
    c.contract.allow_set_aside(&c.hash(1), &599, &c.bob);
    assert_eq!(lock(), Err(Ok(Error::OverAsideLimit)));
    for by in [&c.alice, &c.bob] {
        c.contract.allow_set_aside(&c.hash(1), &600, by);
    }
    c.env.ledger().set_timestamp(EXPIRES);
    assert_eq!(lock(), Err(Ok(Error::NothingToAssign)));
    c.contract
        .approve(&root, &1500, &1, &(EXPIRES + 100), &c.bob, &c.later());
    assert_eq!(lock(), Err(Ok(Error::NothingToAssign))); // one of two
    c.contract
        .approve(&root, &1500, &1, &(EXPIRES + 100), &c.carol, &c.later());
    assert_eq!(lock(), Err(Ok(Error::NothingToAssign))); // the part ended with the old approval
    c.contract.assign(&root, &bill, &owner, &600);
    assert_eq!(c.contract.all_set_aside(), 600);
}

#[test]
fn a_bill_that_paid_somebody_is_paid_after_its_approval_ends() {
    let c = Company::new();
    let supplier = c.supplier(1);
    let owner = Address::generate(&c.env);
    let due = EXPIRES + 10;
    let late = |key: u8| Line {
        due,
        ..c.line(key, 1, 1, 100)
    };
    let (root, lines) = c.approved(std::vec![late(10), late(11)]);
    let (promised, rest) = (lines.get_unchecked(0), lines.get_unchecked(1));
    c.contract.assign(&root, &promised, &owner, &60);
    c.env.ledger().set_timestamp(due);
    let pay = |line: &Line| c.contract.try_pay(&root, &vec![&c.env, line.clone()]);
    assert_eq!(pay(&rest), Err(Ok(Error::BatchExpired)));
    // Approving it again with a smaller total would stop it.
    let smaller = c
        .contract
        .try_approve(&root, &1, &1, &(due + 100), &c.bob, &c.later());
    assert_eq!(smaller, Err(Ok(Error::BatchMismatch)));
    assert_eq!(pay(&promised), Ok(Ok(())));
    assert_eq!((c.balance(&owner), c.balance(&supplier)), (60, 40));
}

#[test]
fn nobody_passes_a_bill_on_to_the_company_itself() {
    let c = Company::new();
    c.supplier(1);
    let (root, lines) = c.approved(std::vec![c.line(10, 1, 1, 100)]);
    let bill = lines.get_unchecked(0);
    let itself = c
        .contract
        .try_assign(&root, &bill, &c.contract.address, &100);
    assert_eq!(itself, Err(Ok(Error::BadAddress)));
    assert!(c.contract.will_pay(&root, &bill).is_some());
}

#[test]
fn a_passed_on_bill_is_paid_after_its_supplier_moves_and_an_approver_leaves() {
    let c = Company::new();
    let supplier = c.supplier(1);
    let [owner, new] = [(); 2].map(|_| Address::generate(&c.env));
    let (root, lines) = c.approved(std::vec![c.line(10, 1, 1, 1500), c.line(11, 1, 1, 7)]);
    let approve = |by: &Address| {
        c.contract
            .try_approve(&root, &1507, &2, &EXPIRES, by, &c.later())
    };
    assert!(approve(&c.bob).is_ok());
    let (passed, rest) = (lines.get_unchecked(0), lines.get_unchecked(1));
    c.contract.assign(&root, &passed, &owner, &passed.amount);
    c.contract.request_change(&c.hash(1), &new);
    let leaves = Some(c.bob.clone());
    for by in [&c.alice, &c.carol] {
        c.contract.request_approver_change(&leaves, &None, by);
    }
    let now = c.env.ledger().timestamp();
    c.env.ledger().set_timestamp(now + WAIT);
    c.contract.apply_change(&c.hash(1));
    c.contract.apply_approver_change(&leaves, &None);
    let pay = |line: &Line| c.contract.try_pay(&root, &vec![&c.env, line.clone()]);
    // The other bill needs both again: a second approver, and the new address.
    assert_eq!(pay(&rest), Err(Ok(Error::SecondApprovalNeeded)));
    let more = Line {
        amount: 1507,
        ..passed.clone()
    };
    assert_eq!(pay(&more), Err(Ok(Error::LineNotInBatch)));
    assert_eq!(pay(&passed), Ok(Ok(())));
    assert_eq!(pay(&passed), Err(Ok(Error::AlreadyPaid)));
    assert!(approve(&c.carol).is_ok());
    assert_eq!(pay(&rest), Err(Ok(Error::LineNotInBatch)));
    let has = [&owner, &supplier, &new].map(|who| c.balance(who));
    assert_eq!(has, [1500, 0, 0]);
}

#[test]
fn after_a_cancel_only_the_locked_parts_are_paid() {
    let c = Company::new();
    let supplier = c.supplier(1);
    let [owner, late] = [(); 2].map(|_| Address::generate(&c.env));
    let (root, lines) = c.approved(std::vec![c.line(10, 1, 1, 1500), c.line(11, 1, 1, 7)]);
    c.again(&root, &c.bob);
    let bill = lines.get_unchecked(0);
    c.contract.assign(&root, &bill, &owner, &75);
    c.contract.cancel(&root, &c.bob);
    // The supplier gives nobody a new part, and gets nothing itself.
    let more = c.contract.try_assign(&root, &bill, &late, &100);
    assert_eq!(more, Err(Ok(Error::NothingToAssign)));
    let pay = |line: &Line| c.contract.try_pay(&root, &vec![&c.env, line.clone()]);
    for line in lines.iter() {
        assert_eq!(pay(&line), Err(Ok(Error::BatchCancelled)));
    }
    assert_eq!(c.contract.all_set_aside(), 75);
    c.contract.pay_part(&bill.keys, &owner);
    assert_eq!((c.balance(&owner), c.balance(&supplier)), (75, 0));
    // Approved again it needs both people again, and what was paid counts.
    let again = |by: &Address| {
        c.contract
            .approve(&root, &1507, &2, &EXPIRES, by, &c.later())
    };
    again(&c.bob);
    assert_eq!(pay(&bill), Err(Ok(Error::SecondApprovalNeeded)));
    again(&c.carol);
    assert_eq!(pay(&bill), Ok(Ok(())));
    assert_eq!((c.balance(&owner), c.balance(&supplier)), (75, 1425));
}

/// A bill of `amount` that is due at `due`, approved by two people. Its supplier paid `owner` with `part`.
fn part_of(c: &Company, amount: i128, due: u64, owner: &Address, part: i128) -> (BytesN<32>, Line) {
    let line = Line {
        due,
        ..c.line(10, 1, 1, amount)
    };
    let (root, lines) = c.approved(std::vec![line]);
    if amount > LIMIT {
        c.again(&root, &c.bob);
    }
    let bill = lines.get_unchecked(0);
    c.contract.assign_waiting(&root, &bill, owner, &part);
    (root, bill)
}

#[test]
fn one_bill_pays_debts_all_the_way_down_the_chain() {
    let c = Company::new();
    let supplier = c.supplier(1);
    let firms: StdVec<_> = (0..9).map(|_| Address::generate(&c.env)).collect();
    let (root, bill) = part_of(&c, 1000, 0, &firms[0], 900);
    // Each firm keeps 100 and pays the next one with the rest.
    for (n, pair) in firms.windows(2).enumerate() {
        let rest = 800 - 100 * n as i128;
        c.contract.pass_on(&bill.keys, &pair[0], &pair[1], &rest);
        // Only who had it signs. Nobody of the company does.
        assert_eq!(c.env.auths().len(), 1);
        assert_eq!(c.env.auths()[0].0, pair[0]);
    }
    assert_eq!(c.contract.all_set_aside(), 900);
    c.contract.pay(&root, &vec![&c.env, bill]);
    assert!(firms.iter().all(|firm| c.balance(firm) == 100));
    assert_eq!((c.balance(&supplier), c.contract.all_set_aside()), (100, 0));
}

#[test]
fn nobody_passes_on_more_than_its_own_part() {
    let c = Company::new();
    let supplier = c.supplier(1);
    let [owner, next] = [(); 2].map(|_| Address::generate(&c.env));
    let (root, bill) = part_of(&c, 100, 0, &owner, 60);
    let pass = |from: &Address, to: &Address, amount: i128| {
        c.contract.try_pass_on(&bill.keys, from, to, &amount)
    };
    for amount in [0, -1, 61] {
        assert_eq!(pass(&owner, &next, amount), Err(Ok(Error::BadAmount)));
    }
    for stranger in [&next, &supplier, &c.alice] {
        let refused = pass(stranger, &c.bob, 1);
        assert_eq!(refused, Err(Ok(Error::NothingToAssign)));
    }
    for nowhere in [&owner, &c.contract.address] {
        assert_eq!(pass(&owner, nowhere, 60), Err(Ok(Error::BadAddress)));
    }
    let other_bill = vec![&c.env, c.hash(11)];
    let refused = c.contract.try_pass_on(&other_bill, &owner, &next, &1);
    assert_eq!(refused, Err(Ok(Error::NothingToAssign)));
    // The same money is not used twice.
    assert_eq!(pass(&owner, &next, 60), Ok(Ok(())));
    assert_eq!(pass(&owner, &next, 1), Err(Ok(Error::NothingToAssign)));
    c.contract.pay(&root, &vec![&c.env, bill.clone()]);
    assert_eq!(pass(&next, &owner, 1), Err(Ok(Error::NothingToAssign)));
    let has = [&owner, &next, &supplier].map(|who| c.balance(who));
    assert_eq!(has, [0, 60, 40]);
}

#[test]
fn a_part_of_a_joined_bill_is_passed_on_with_all_its_invoices() {
    let c = Company::new();
    c.supplier(1);
    let [owner, next] = [(); 2].map(|_| Address::generate(&c.env));
    let (root, lines) = c.approved(std::vec![c.joined_line(&[10, 11], 1, 500)]);
    let bill = lines.get_unchecked(0);
    c.contract.assign(&root, &bill, &owner, &200);
    let none = c
        .contract
        .try_pass_on(&c_keys(&c, &[]), &owner, &next, &200);
    assert_eq!(none, Err(Ok(Error::NoReference)));
    for some in [&[10][..], &[10, 12]] {
        let refused = c
            .contract
            .try_pass_on(&c_keys(&c, some), &owner, &next, &200);
        assert_eq!(refused, Err(Ok(Error::AssignedApart)));
        let refused = c.contract.try_pay_part(&c_keys(&c, some), &owner);
        assert_eq!(refused, Err(Ok(Error::AssignedApart)));
    }
    c.contract.pass_on(&bill.keys, &owner, &next, &200);
    c.contract.pay_part(&bill.keys, &next);
    c.contract.pay(&root, &lines);
    assert_eq!((c.balance(&owner), c.balance(&next)), (0, 200));
}

fn c_keys(c: &Company, keys: &[u8]) -> Vec<BytesN<32>> {
    c.joined_line(keys, 1, 1).keys
}

#[test]
fn a_part_is_paid_alone_when_the_rest_of_the_bill_cannot_be() {
    let c = Company::with(30);
    let supplier = c.supplier(1);
    let [owner, other] = [(); 2].map(|_| Address::generate(&c.env));
    let due = START + 500;
    let (root, bill) = part_of(&c, 40, due, &owner, 15);
    c.contract.assign(&root, &bill, &other, &10);
    let part = |to: &Address| c.contract.try_pay_part(&bill.keys, to);
    assert_eq!(part(&owner), Err(Ok(Error::TooEarly)));
    c.env.ledger().set_timestamp(due);
    // The supplier's 15 are not all there: 30 minus the 25 that are set aside.
    let whole = c.contract.try_pay(&root, &vec![&c.env, bill.clone()]);
    assert_eq!(whole, Err(Ok(Error::NotCovered)));
    assert_eq!(part(&owner), Ok(Ok(())));
    assert!(c.env.auths().is_empty()); // anyone may call
    assert_eq!(part(&owner), Err(Ok(Error::NothingToAssign)));
    assert_eq!(part(&supplier), Err(Ok(Error::NothingToAssign)));
    assert_eq!((c.balance(&owner), c.contract.all_set_aside()), (15, 10));
    // The supplier cannot use the paid part again.
    let more = c.contract.try_assign(&root, &bill, &other, &16);
    assert_eq!(more, Err(Ok(Error::BadAmount)));
    // With more money the rest is paid, and nobody is paid twice.
    StellarAssetClient::new(&c.env, &c.token.address).mint(&c.contract.address, &10);
    c.contract.pay(&root, &vec![&c.env, bill.clone()]);
    let has = [&owner, &other, &supplier, &c.contract.address].map(|who| c.balance(who));
    assert_eq!(has, [15, 10, 15, 0]);
    assert_eq!(part(&other), Err(Ok(Error::NothingToAssign)));
}

#[test]
fn a_part_that_is_paid_counts_when_the_bill_is_approved_again() {
    let c = Company::new();
    let supplier = c.supplier(1);
    let owner = Address::generate(&c.env);
    let (root, bill) = part_of(&c, 100, 0, &owner, 60);
    c.contract.pay_part(&bill.keys, &owner);
    c.contract.cancel(&root, &c.bob);
    let (less, small) = c.approved(std::vec![c.line(10, 1, 1, 59)]);
    let paid = c.contract.try_pay(&less, &small);
    assert_eq!(paid, Err(Ok(Error::BadAmount)));
    c.pay_one(c.line(10, 1, 1, 90));
    assert_eq!((c.balance(&owner), c.balance(&supplier)), (60, 30));
}

#[test]
fn a_pause_holds_a_part_back_for_seven_days_at_most() {
    let c = Company::new();
    c.supplier(1);
    let [owner, next] = [(); 2].map(|_| Address::generate(&c.env));
    let due = START + 500;
    let (root, bill) = part_of(&c, 100, due, &owner, 60);
    c.contract.pause(&c.carol);
    let part = |to: &Address| c.contract.try_pay_part(&bill.keys, to);
    let pass = || c.contract.try_pass_on(&bill.keys, &owner, &next, &60);
    c.env.ledger().set_timestamp(due + MAX_PAUSE - 1);
    assert_eq!(part(&owner), Err(Ok(Error::Paused)));
    assert_eq!(pass(), Err(Ok(Error::Paused)));
    c.contract.pause(&c.bob); // again does not make it longer
    c.env.ledger().set_timestamp(due + MAX_PAUSE);
    assert_eq!(pass(), Ok(Ok(())));
    assert_eq!(part(&next), Ok(Ok(())));
    assert_eq!(c.balance(&next), 60);
    // Everything else stays stopped.
    let whole = c.contract.try_pay(&root, &vec![&c.env, bill.clone()]);
    assert_eq!(whole, Err(Ok(Error::Paused)));
}

#[test]
fn a_wallet_that_stopped_accepting_the_money_holds_nobody_else_back() {
    let c = Company::new();
    let supplier = c.supplier(1);
    let [closed, owner] = [(); 2].map(|_| Address::generate(&c.env));
    let (root, bill) = part_of(&c, 100, 0, &closed, 60);
    c.contract.assign(&root, &bill, &owner, &10);
    let token = StellarAssetClient::new(&c.env, &c.token.address);
    token.set_authorized(&closed, &false);
    c.contract.pay(&root, &vec![&c.env, bill.clone()]);
    let has = [&closed, &owner, &supplier].map(|who| c.balance(who));
    assert_eq!(has, [0, 10, 30]);
    // Its money stays set aside until the wallet takes it.
    assert_eq!(c.contract.all_set_aside(), 60);
    assert!(c.contract.try_pay_part(&bill.keys, &closed).is_err());
    token.set_authorized(&closed, &true);
    c.contract.pay_part(&bill.keys, &closed);
    assert_eq!((c.balance(&closed), c.contract.all_set_aside()), (60, 0));
}

#[test]
fn nothing_is_set_aside_before_two_people_allow_it() {
    let c = Company::just_opened(FUNDS);
    c.supplier(1);
    let owner = Address::generate(&c.env);
    let (root, lines) = c.approved(std::vec![c.line(10, 1, 1, 100)]);
    let bill = lines.get_unchecked(0);
    let assign = |amount: i128| c.contract.try_assign(&root, &bill, &owner, &amount).is_ok();
    let allow = |most: i128, who: &Address| c.contract.try_allow_set_aside(&c.hash(1), &most, who);
    let first = c.contract.try_assign(&root, &bill, &owner, &5);
    assert_eq!(first, Err(Ok(Error::OverAsideLimit)));
    assert_eq!(allow(50, &c.alice), Ok(Ok(false)));
    assert_eq!(allow(50, &c.alice), Err(Ok(Error::SamePerson)));
    assert_eq!(allow(-1, &c.bob), Err(Ok(Error::BadAmount)));
    assert_eq!(allow(50, &owner), Err(Ok(Error::NotApprover)));
    assert!(!assign(5));
    // Another amount is a new question.
    assert_eq!(allow(60, &c.bob), Ok(Ok(false)));
    assert_eq!(allow(60, &c.alice), Ok(Ok(true)));
    assert_eq!(c.contract.aside_of(&c.hash(1)).most, 60);
    assert!(assign(60) && !assign(1));
    // One person lowers it. What is set aside stays.
    assert_eq!(allow(0, &c.carol), Ok(Ok(true)));
    assert!(!assign(1));
    assert_eq!(c.contract.all_set_aside(), 60);
    c.contract.pay_part(&bill.keys, &owner);
    assert_eq!(c.balance(&owner), 60);
}

#[test]
fn only_who_signs_can_pass_on_or_allow() {
    let c = Company::new();
    c.supplier(1);
    let [owner, next] = [(); 2].map(|_| Address::generate(&c.env));
    let (_, bill) = part_of(&c, 100, 0, &owner, 60);
    c.env.set_auths(&[]);
    let pass = c.contract.try_pass_on(&bill.keys, &owner, &next, &60);
    assert!(pass.is_err());
    assert!(c
        .contract
        .try_allow_set_aside(&c.hash(1), &0, &c.alice)
        .is_err());
    assert_eq!(c.contract.set_aside(&c.hash(10)).unwrap().parts.len(), 1);
}

#[test]
fn a_new_approval_brings_back_no_old_part_and_no_old_offer() {
    for cancelled in [true, false] {
        let c = Company::with(0);
        let supplier = c.supplier(1);
        let [owner, next] = [(); 2].map(|_| Address::generate(&c.env));
        let (root, lines) = c.approved(std::vec![c.line(10, 1, 1, 400), c.line(11, 1, 1, 500)]);
        let (bill, other) = (lines.get_unchecked(0), lines.get_unchecked(1));
        c.contract.assign_waiting(&root, &bill, &owner, &300);
        c.contract.offer(&root, &other, &100);
        if cancelled {
            c.contract.cancel(&root, &c.bob);
        } else {
            c.env.ledger().set_timestamp(EXPIRES);
        }
        StellarAssetClient::new(&c.env, &c.token.address).mint(&c.contract.address, &900);
        let later = EXPIRES + 100;
        for who in [&c.alice, &c.bob] {
            c.contract.approve(&root, &900, &2, &later, who, &c.later());
        }
        assert_eq!(c.contract.set_aside(&c.hash(10)), None);
        let lock = c.contract.try_lock(&root, &bill);
        assert_eq!(lock, Err(Ok(Error::NothingToAssign)));
        let pass = c.contract.try_pass_on(&bill.keys, &owner, &next, &300);
        assert_eq!(pass, Err(Ok(Error::NothingToAssign)));
        let early = c.contract.try_pay_early(&root, &other, &100, &c.bob);
        assert_eq!(early, Err(Ok(Error::NoOffer)));
        c.contract.pay(&root, &lines);
        let has = [&owner, &next, &supplier].map(|who| c.balance(who));
        assert_eq!((has, c.contract.all_set_aside()), ([0, 0, 900], 0));
    }
}

#[test]
fn one_supplier_never_uses_what_is_kept_for_another() {
    let c = Company::just_opened(FUNDS);
    let owner = Address::generate(&c.env);
    let bills = [(1, 800), (2, 100)].map(|(n, amount)| {
        c.supplier(n);
        let (root, lines) = c.approved(std::vec![c.line(10 + n, 1, n, amount)]);
        (root, lines.get_unchecked(0))
    });
    let assign = |n: usize, amount: i128| {
        let (root, bill) = &bills[n];
        c.contract.try_assign(root, bill, &owner, &amount)
    };
    for who in [&c.alice, &c.bob] {
        c.contract.allow_set_aside(&c.hash(2), &100, who);
        // Two people who name two suppliers did not agree.
        let one = c.contract.allow_set_aside(&c.hash(1), &700, &c.alice);
        assert!(!one);
        c.contract.allow_set_aside(&c.hash(1), &701, &c.alice);
    }
    assert_eq!(assign(0, 800), Err(Ok(Error::OverAsideLimit)));
    assert!(assign(1, 100).is_ok());
    c.contract.allow_set_aside(&c.hash(1), &701, &c.bob);
    assert_eq!(assign(0, 702), Err(Ok(Error::OverAsideLimit)));
    assert!(assign(0, 701).is_ok());
    let has = |n: u8| c.contract.aside_of(&c.hash(n));
    assert_eq!((has(1).most, has(1).now), (701, 701));
    assert_eq!((has(2).most, has(2).now), (100, 100));
    c.contract.pay_part(&bills[0].1.keys, &owner);
    assert_eq!((has(1).now, has(2).now), (0, 100));
    assert_eq!(c.contract.all_set_aside(), 100);
}

#[test]
fn a_part_is_refused_at_once_for_a_wallet_that_cannot_take_the_money() {
    let c = Company::with(10);
    c.supplier(1);
    // An account of the network that never opened a line for this token.
    let account = xdr::ScAddress::Account(xdr::AccountId(xdr::PublicKey::PublicKeyTypeEd25519(
        xdr::Uint256([5; 32]),
    )));
    let closed = Address::try_from_val(&c.env, &ScVal::Address(account)).unwrap();
    let (root, lines) = c.approved(std::vec![c.line(10, 1, 1, 100)]);
    let bill = lines.get_unchecked(0);
    // The money is not there, so nothing would be sent now. It is refused all the same.
    assert!(c
        .contract
        .try_assign_waiting(&root, &bill, &closed, &60)
        .is_err());
    let open = Address::generate(&c.env);
    c.contract.assign_waiting(&root, &bill, &open, &60);
    assert!(c
        .contract
        .try_pass_on(&bill.keys, &open, &closed, &60)
        .is_err());
    assert_eq!(c.contract.set_aside(&c.hash(10)).unwrap().parts.len(), 1);
}

#[test]
fn a_part_that_waits_ends_in_the_second_that_its_approval_ends() {
    let c = Company::with(10);
    c.supplier(1);
    let [owner, next] = [(); 2].map(|_| Address::generate(&c.env));
    let (root, lines) = c.approved(std::vec![c.line(10, 1, 1, 100)]);
    let bill = lines.get_unchecked(0);
    c.contract.assign_waiting(&root, &bill, &owner, &60);
    c.env.ledger().set_timestamp(EXPIRES - 1);
    c.contract.pass_on(&bill.keys, &owner, &next, &60);
    c.env.ledger().set_timestamp(EXPIRES);
    let late = c.contract.try_pass_on(&bill.keys, &next, &owner, &60);
    assert_eq!(late, Err(Ok(Error::NothingToAssign)));
}

#[test]
fn a_supplier_that_used_all_of_its_bill_holds_nobody_back_when_its_wallet_is_closed() {
    let c = Company::new();
    let supplier = c.supplier(1);
    let owner = Address::generate(&c.env);
    let (root, bill) = part_of(&c, 100, 0, &owner, 100);
    StellarAssetClient::new(&c.env, &c.token.address).set_authorized(&supplier, &false);
    c.contract.pay(&root, &vec![&c.env, bill]);
    assert_eq!((c.balance(&owner), c.contract.all_set_aside()), (100, 0));
}
