//! Rule 4: approvals fix every detail, and one person alone may approve only so much.

use super::*;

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
    let approve = |total: i128, who: &Address| {
        c.contract
            .try_approve(&root, &total, &1, &EXPIRES, who, &c.later())
    };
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
    c.contract
        .approve(&root, &100, &1, &EXPIRES, &c.alice, &c.later());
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
        for who in [&c.alice, &c.bob] {
            c.contract
                .approve(&root, &total, &count, &EXPIRES, who, &c.later());
        }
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
                .try_approve(&root, &total, &count, &EXPIRES, &c.alice, &c.later()),
            Error::BadAmount
        );
    }
    c.contract
        .approve(&root, &5, &1, &EXPIRES, &c.alice, &c.later());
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
        c.contract
            .approve(&root, &i128::MAX, &2, &EXPIRES, who, &c.later());
    }
    let lines = Vec::from_slice(&c.env, &lines);
    assert_refused!(c.contract.try_pay(&root, &lines), Error::Overflow);

    // Across payments on one key.
    c.pay_one(c.line(20, 1, 1, 5));
    c.contract
        .approve_repeat(&c.hash(20), &2, &i128::MAX, &c.hash(1), &c.bob);
    let (root, lines) = c.approved(std::vec![c.line(20, 2, 1, i128::MAX)]);
    c.contract
        .approve(&root, &i128::MAX, &1, &EXPIRES, &c.carol, &c.later());
    assert_refused!(c.contract.try_pay(&root, &lines), Error::Overflow);
}

#[test]
fn rule4_a_payment_above_the_balance_is_refused_and_not_recorded() {
    let c = Company::new();
    c.supplier(1);
    let total = FUNDS + 1;
    let (root, lines) = c.approved(std::vec![c.line(10, 1, 1, total)]);
    c.contract
        .approve(&root, &total, &1, &EXPIRES, &c.bob, &c.later());
    assert!(c.contract.try_pay(&root, &lines).is_err());
    assert_eq!(c.contract.paid(&c.hash(10)).count, 0);
}

#[test]
fn rule4_only_approvers_can_approve_and_they_must_sign() {
    let c = Company::new();
    let approve = |who: &Address| {
        c.contract
            .try_approve(&c.hash(99), &5, &1, &EXPIRES, who, &c.later())
    };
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

// ---- Rule 4: what one person may approve within the window ----

#[test]
fn window_a_split_payment_needs_a_second_person() {
    let c = Company::new();
    let supplier = c.supplier(1);
    let (first, first_lines) = c.approved_by(&c.alice, 10, LIMIT - 1);
    assert_eq!(c.contract.left_for_one(), 1);
    let (second, second_lines) = c.approved_by(&c.alice, 11, 2);
    c.contract.pay(&first, &first_lines);
    assert_refused!(
        c.contract.try_pay(&second, &second_lines),
        Error::SecondApprovalNeeded
    );
    // A batch that needs two uses up nothing. The last unit is still free.
    let (third, third_lines) = c.approved_by(&c.alice, 12, 1);
    c.contract.pay(&third, &third_lines);
    c.again(&second, &c.bob);
    c.contract.pay(&second, &second_lines);
    assert_eq!(c.balance(&supplier), LIMIT + 2);
}

#[test]
fn window_two_people_cannot_split_a_payment_between_them() {
    let c = Company::new();
    c.supplier(1);
    c.approved_by(&c.alice, 10, 600);
    let (root, lines) = c.approved_by(&c.bob, 11, 600);
    assert_refused!(
        c.contract.try_pay(&root, &lines),
        Error::SecondApprovalNeeded
    );
}

#[test]
fn window_it_rolls_and_has_no_edge_to_split_across() {
    let c = Company::new();
    c.supplier(1);
    let at = |seconds: u64| c.env.ledger().set_timestamp(START + seconds);
    c.approved_by(&c.alice, 10, 400);
    at(WINDOW / 2);
    c.approved_by(&c.alice, 11, 600);
    at(WINDOW - 1);
    assert_eq!(c.contract.left_for_one(), 0);
    at(WINDOW);
    assert_eq!(c.contract.left_for_one(), 400);
    at(WINDOW + WINDOW / 2 - 1);
    assert_eq!(c.contract.left_for_one(), 400);
    at(WINDOW + WINDOW / 2);
    assert_eq!(c.contract.left_for_one(), LIMIT);
}

#[test]
fn window_cancelling_or_waiting_does_not_undo_the_decision() {
    let c = Company::new();
    c.supplier(1);
    let (used, _) = c.approved_by(&c.alice, 10, LIMIT);
    c.contract.cancel(&used, &c.alice);
    assert_eq!(c.contract.left_for_one(), 0);
    let (root, lines) = c.approved_by(&c.alice, 11, 1);
    let expires = START + 2 * WINDOW;
    c.contract.cancel(&root, &c.alice);
    c.contract
        .approve(&root, &1, &1, &expires, &c.alice, &c.later());
    c.env.ledger().set_timestamp(START + WINDOW);
    assert_eq!(c.contract.left_for_one(), LIMIT);
    assert_refused!(
        c.contract.try_pay(&root, &lines),
        Error::SecondApprovalNeeded
    );
}

#[test]
fn window_many_small_batches_cannot_fill_the_list_and_block_approvals() {
    let c = Company::new();
    c.supplier(1);
    for key in 1..=MAX_ALONE as u8 {
        c.approved_by(&c.alice, key, 1);
    }
    assert_eq!(c.contract.left_for_one(), 0);
    let (root, lines) = c.approved_by(&c.alice, 200, 1);
    assert!(c.contract.batch(&root).unwrap().needs_two);
    c.again(&root, &c.bob);
    c.contract.pay(&root, &lines);
}

// ---- What another contract can ask ----

#[test]
fn a_bill_will_be_paid_only_while_it_is_approved_and_open() {
    let c = Company::new();
    let supplier = Some(c.supplier(1));
    let (root, lines) = c.approved(std::vec![c.line(10, 1, 1, 1500), c.line(11, 1, 1, 7)]);
    let asks = |line: &Line| c.contract.will_pay(&root, line);
    let (bill, other) = (lines.get_unchecked(0), lines.get_unchecked(1));
    assert_eq!(asks(&bill), None); // one of two approvals
    c.contract
        .approve(&root, &1507, &2, &EXPIRES, &c.bob, &c.later());
    assert_eq!(asks(&bill), supplier);
    let made_up = Line {
        amount: 1501,
        ..bill.clone()
    };
    assert_eq!(asks(&made_up), None);
    assert_eq!(c.contract.will_pay(&c.hash(5), &bill), None);
    c.contract.pay(&root, &vec![&c.env, bill.clone()]);
    assert_eq!((asks(&bill), asks(&other)), (None, supplier.clone()));
    c.contract.pause(&c.carol);
    assert_eq!(asks(&other), None);
    c.contract.resume(&c.alice);
    c.contract.resume(&c.bob);
    assert_eq!(asks(&other), supplier);
    c.env.ledger().set_timestamp(EXPIRES);
    assert_eq!(asks(&other), None);
}

#[test]
fn a_cancelled_or_repeated_bill_is_nothing_to_pass_on() {
    let c = Company::new();
    c.supplier(1);
    c.pay_one(c.line(10, 1, 1, 300));
    let (again, twice) = c.approved(std::vec![c.line(10, 2, 1, 300)]);
    assert_eq!(c.contract.will_pay(&again, &twice.get_unchecked(0)), None);
    let (root, lines) = c.approved(std::vec![c.line(12, 1, 1, 100)]);
    assert!(c
        .contract
        .will_pay(&root, &lines.get_unchecked(0))
        .is_some());
    c.contract.cancel(&root, &c.bob);
    assert_eq!(c.contract.will_pay(&root, &lines.get_unchecked(0)), None);
}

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
    // The supplier moves and the company cancels. The bill is agreed, so what is left still counts, for
    // the supplier's new address, which signs from now on.
    c.contract.request_change(&c.hash(1), &new);
    let now = c.env.ledger().timestamp();
    c.env.ledger().set_timestamp(now + WAIT);
    c.contract.apply_change(&c.hash(1));
    c.contract.cancel(&root, &c.bob);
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
fn a_bill_has_ten_parts_at_most_and_all_of_them_are_paid() {
    let c = Company::new();
    let supplier = c.supplier(1);
    let (root, lines) = c.approved(std::vec![c.line(10, 1, 1, 100)]);
    let bill = lines.get_unchecked(0);
    let owners: std::vec::Vec<_> = (0..11).map(|_| Address::generate(&c.env)).collect();
    for owner in &owners[..10] {
        c.contract.assign(&root, &bill, owner, &9);
    }
    let one_more = c.contract.try_assign(&root, &bill, &owners[10], &1);
    assert_eq!(one_more, Err(Ok(Error::NothingToAssign)));
    c.contract.pay(&root, &lines);
    assert!(owners[..10].iter().all(|owner| c.balance(owner) == 9));
    assert_eq!(c.balance(&supplier), 10);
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
    assert_eq!(paid, Err(Ok(Error::NotCovered)));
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
    assert_eq!(c.contract.set_aside(&c.hash(10)), None);
}

#[test]
fn nobody_pays_with_a_bill_that_the_company_has_no_money_for() {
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
    assert!(pay_with(1, 40).is_ok());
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
fn a_bill_is_paid_when_it_is_due_and_not_before() {
    let c = Company::new();
    let supplier = c.supplier(1);
    let due = EXPIRES - 10;
    let early = Line {
        due,
        ..c.line(10, 1, 1, 100)
    };
    let (root, lines) = c.approved(std::vec![early]);
    let bill = lines.get_unchecked(0);
    // It can be passed on while it waits.
    assert_eq!(c.contract.will_pay(&root, &bill), Some(supplier.clone()));
    let pay = |line: &Line| c.contract.try_pay(&root, &vec![&c.env, line.clone()]);
    assert_eq!(pay(&bill), Err(Ok(Error::TooEarly)));
    let sooner = Line {
        due: 0,
        ..bill.clone()
    };
    assert_eq!(pay(&sooner), Err(Ok(Error::LineNotInBatch)));
    c.env.ledger().set_timestamp(due);
    assert_eq!(pay(&bill), Ok(Ok(())));
    assert_eq!(c.balance(&supplier), 100);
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
fn a_cancel_does_not_stop_a_bill_that_was_signed_over() {
    let c = Company::new();
    let supplier = c.supplier(1);
    let owner = Address::generate(&c.env);
    let (root, lines) = c.approved(std::vec![c.line(10, 1, 1, 100), c.line(11, 1, 1, 7)]);
    c.again(&root, &c.bob);
    let (passed, rest) = (lines.get_unchecked(0), lines.get_unchecked(1));
    c.contract.assign(&root, &passed, &owner, &passed.amount);
    c.contract.cancel(&root, &c.bob);
    // One person alone cannot start the approvals from zero either.
    let restart = c
        .contract
        .try_approve(&root, &107, &2, &EXPIRES, &c.bob, &c.later());
    assert_eq!(restart, Err(Ok(Error::BatchCancelled)));
    let pay = |line: &Line| c.contract.try_pay(&root, &vec![&c.env, line.clone()]);
    assert_eq!(pay(&rest), Err(Ok(Error::BatchCancelled)));
    assert_eq!(pay(&passed), Ok(Ok(())));
    assert_eq!((c.balance(&owner), c.balance(&supplier)), (100, 0));
}

#[test]
fn a_supplier_takes_less_and_is_paid_before_the_day() {
    let c = Company::new();
    let supplier = c.supplier(1);
    let early = Line {
        due: EXPIRES - 10,
        ..c.line(10, 1, 1, 1000)
    };
    let (root, lines) = c.approved(std::vec![early, c.line(11, 1, 1, 200)]);
    let (bill, rest) = (lines.get_unchecked(0), lines.get_unchecked(1));
    let pay = |amount: i128| c.contract.try_pay_early(&root, &bill, &amount, &c.bob);
    let offer = |amount: i128| c.contract.try_offer(&root, &bill, &amount);
    assert_eq!(offer(950), Err(Ok(Error::NothingToAssign))); // one of two approvals
    c.again(&root, &c.bob);
    assert_eq!(pay(950), Err(Ok(Error::NoOffer)));
    for amount in [0, -1, 1001] {
        assert_eq!(offer(amount), Err(Ok(Error::BadAmount)));
    }
    assert_eq!(offer(900), Ok(Ok(())));
    // The supplier signs its own number, and nobody else has to.
    assert_eq!(c.env.auths().len(), 1);
    assert_eq!(c.env.auths()[0].0, supplier);
    assert_eq!(offer(950), Ok(Ok(())));
    // Not what an older offer said, and nothing else.
    for amount in [900, 949, 1000] {
        assert_eq!(pay(amount), Err(Ok(Error::NoOffer)));
    }
    let stranger = c
        .contract
        .try_pay_early(&root, &bill, &950, &Address::generate(&c.env));
    assert_eq!(stranger, Err(Ok(Error::NotApprover)));
    assert_eq!(pay(950), Ok(Ok(())));
    assert_eq!(c.balance(&supplier), 950);
    // The bill is paid for good, also on its day.
    let paid = c.contract.paid(&c.hash(10));
    assert_eq!((paid.total, paid.count), (950, 1));
    assert_eq!(pay(950), Err(Ok(Error::NoOffer)));
    assert_eq!(offer(900), Err(Ok(Error::NothingToAssign)));
    c.env.ledger().set_timestamp(EXPIRES - 10);
    let on_its_day = c.contract.try_pay(&root, &vec![&c.env, bill.clone()]);
    assert_eq!(on_its_day, Err(Ok(Error::AlreadyPaid)));
    c.contract.pay(&root, &vec![&c.env, rest]);
    assert_eq!(c.balance(&supplier), 1150);
}

#[test]
fn an_offer_ends_when_the_bill_is_cancelled_or_signed_over() {
    let c = Company::new();
    c.supplier(1);
    let (root, lines) = c.approved(std::vec![c.line(10, 1, 1, 100), c.line(11, 1, 1, 100)]);
    let pay = |n: u32| {
        c.contract
            .try_pay_early(&root, &lines.get_unchecked(n), &90, &c.alice)
    };
    for line in lines.iter() {
        c.contract.offer(&root, &line, &90);
    }
    let owner = Address::generate(&c.env);
    c.contract.assign(
        &root,
        &lines.get_unchecked(0),
        &owner,
        &lines.get_unchecked(0).amount,
    );
    assert_eq!(pay(0), Err(Ok(Error::NothingToAssign)));
    c.contract.cancel(&root, &c.bob);
    assert_eq!(pay(1), Err(Ok(Error::NothingToAssign)));
}
