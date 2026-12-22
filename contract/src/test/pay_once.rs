//! Rules 1 to 3: a key pays once, more needs a second person, and no reference means no payment.

use super::*;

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
