//! The example of the README, against the real built contract: a company pays an invoice once, and a lender
//! who gave the supplier the money early gets it.
use bankfile_client::{Client, Error, Line, Person, WASM};
use ed25519_dalek::{Signer, SigningKey};
use soroban_sdk::{
    testutils::{Address as _, Ledger as _},
    token::{StellarAssetClient, TokenClient},
    vec,
    xdr::ToXdr,
    Address, BytesN, Env,
};

#[path = "lender/src/lib.rs"]
mod lender;
use lender::{Lender, LenderClient};

#[test]
fn an_invoice_is_paid_once_and_lent_on_once() {
    let env = Env::default();
    env.mock_all_auths();
    env.ledger().set_timestamp(1_800_000_000);
    let [ana, ben, carla, supplier] = [(); 4].map(|_| Address::generate(&env));
    let token = env
        .register_stellar_asset_contract_v2(Address::generate(&env))
        .address();
    // Each person signs with a wallet and with the key of the company's own page.
    let mut people = vec![&env];
    for who in [&ana, &ben, &carla] {
        people.push_back(Person {
            address: who.clone(),
            page: Address::generate(&env),
        });
    }
    // People, token, what one person may approve alone (nothing), seconds a change waits, seconds the limit counts.
    let id = env.register(WASM, (people, token.clone(), 0i128, 60u64, 86_400u64));
    StellarAssetClient::new(&env, &token).mint(&id, &1_000);
    let payouts = Client::new(&env, &id);
    let money = TokenClient::new(&env, &token);
    let lender = LenderClient::new(&env, &env.register(Lender, (id.clone(),)));
    StellarAssetClient::new(&env, &token).mint(&lender.address, &1_000);

    let (invoice, payee) = (
        BytesN::from_array(&env, &[1; 32]),
        BytesN::from_array(&env, &[2; 32]),
    );
    // Carla ordered from the supplier and sends a code. Who has it says where to pay.
    let code = SigningKey::from_bytes(&[7; 32]);
    let public = BytesN::from_array(&env, code.verifying_key().as_bytes());
    payouts.vouch(&payee, &public, &carla);
    let mut said = id.clone().to_xdr(&env);
    said.append(payee.as_ref());
    said.append(&supplier.clone().to_xdr(&env));
    let said: std::vec::Vec<u8> = said.iter().collect();
    let signature = BytesN::from_array(&env, &code.sign(&said).to_bytes());
    payouts.link_payee(&payee, &supplier, &signature);
    let line = Line {
        keys: vec![&env, invoice],
        seq: 1,
        payee_hash: payee,
        amount: 400,
        proof: vec![&env],
    };
    let root = payouts.line_hash(&line); // with one line, its hash is the root
    let (lines, expires) = (vec![&env, line], env.ledger().timestamp() + 3600);

    payouts.approve(&root, &400, &1, &expires, &ana, &vec![&env]);
    assert_eq!(
        payouts.try_pay(&root, &lines),
        Err(Ok(Error::SecondApprovalNeeded.into()))
    );
    let bill = lines.get_unchecked(0);
    let borrows = |bill: &Line| lender.try_lend(&supplier, &root, bill).is_ok();
    assert!(!borrows(&bill)); // only Ana approved it
    payouts.approve(&root, &400, &1, &expires, &ben, &vec![&env]);
    let made_up = Line {
        keys: vec![&env, BytesN::from_array(&env, &[9; 32])],
        ..bill.clone()
    };
    assert!(!borrows(&made_up)); // no such bill in what they approved
    assert!(borrows(&bill)); // approved and not paid yet, so the lender gives all of it now
    assert_eq!(money.balance(&supplier), 400);
    assert!(!borrows(&bill)); // once
    let other = LenderClient::new(&env, &env.register(Lender, (id.clone(),)));
    StellarAssetClient::new(&env, &token).mint(&other.address, &1_000);
    assert!(other.try_lend(&supplier, &root, &bill).is_err()); // nor from another lender
    payouts.pay(&root, &lines);
    assert_eq!(
        (money.balance(&lender.address), money.balance(&supplier)),
        (1_000, 400)
    ); // the company paid the lender
    assert!(!borrows(&bill)); // paid: nobody can borrow on it any more
    assert_eq!(
        payouts.try_pay(&root, &lines),
        Err(Ok(Error::AlreadyPaid.into()))
    );
    // The same invoice again with another sum and a new approval of two people: still refused. Another one is paid.
    for (number, amount, refused) in [(1u8, 300i128, true), (3, 400, false)] {
        let line = Line {
            keys: vec![&env, BytesN::from_array(&env, &[number; 32])],
            amount,
            ..lines.get_unchecked(0)
        };
        let root = payouts.line_hash(&line);
        for who in [&ana, &ben] {
            payouts.approve(&root, &amount, &1, &expires, who, &vec![&env]);
        }
        let paid = payouts.try_pay(&root, &vec![&env, line]);
        assert_eq!(paid == Err(Ok(Error::AlreadyPaid.into())), refused);
    }
    assert_eq!(money.balance(&supplier), 400 + 400);
}
