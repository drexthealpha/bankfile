//! The example of the README, against the real built contract: a company pays an invoice once, and its
//! supplier pays a seller with that bill.
use bankfile_client::{Client, Error, Line, Person, WASM};
use ed25519_dalek::{Signer, SigningKey};
use soroban_sdk::{
    testutils::{Address as _, Ledger as _},
    token::{StellarAssetClient, TokenClient},
    vec,
    xdr::ToXdr,
    Address, BytesN, Env,
};

#[path = "seller/src/lib.rs"]
mod seller;
use seller::{Seller, SellerClient};

#[test]
fn an_invoice_is_paid_once_and_passed_on_once() {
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
    let wallets = [(); 2].map(|_| Address::generate(&env));
    let [seller, other] = [0, 1].map(|n: usize| {
        let at = env.register(Seller, (id.clone(), wallets[n].clone()));
        SellerClient::new(&env, &at)
    });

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
        due: 0,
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
    let takes = |bill: &Line, amount: i128| {
        let ordered = seller.try_pay_order(&supplier, &7, &root, bill, &amount);
        ordered.is_ok()
    };
    assert!(!takes(&bill, 300)); // only Ana approved it
    payouts.approve(&root, &400, &1, &expires, &ben, &vec![&env]);
    let made_up = Line {
        keys: vec![&env, BytesN::from_array(&env, &[9; 32])],
        ..bill.clone()
    };
    assert!(!takes(&made_up, 300)); // no such bill in what they approved
    assert!(!takes(&bill, 300)); // the company does not let its bills pay others yet
    payouts.allow_set_aside(&400, &ana);
    assert!(!takes(&bill, 300)); // one person asked for it
    payouts.allow_set_aside(&400, &ben);
    assert!(takes(&bill, 300)); // approved and not paid yet: worth all of it
    assert_eq!(seller.paid(&supplier, &7), 300);
    assert!(!takes(&bill, 300)); // only 100 is left
    let other = |amount: i128| other.try_pay_order(&supplier, &1, &root, &bill, &amount);
    assert!(other(101).is_err()); // for another seller too
    assert!(other(60).is_ok());
    // The first seller owes 200 to somebody too, and pays that with its part.
    let mine = Address::generate(&env);
    payouts.pass_on(&bill.keys, &wallets[0], &mine, &200);
    payouts.pay_part(&bill.keys, &mine); // it can be paid alone
    payouts.pay(&root, &lines);
    assert_eq!(
        [&wallets[0], &wallets[1], &mine, &supplier].map(|who| money.balance(who)),
        [100, 60, 200, 40]
    ); // the company paid each its part, and the supplier the rest
    assert!(!takes(&bill, 1)); // paid: worth nothing any more
    assert_eq!(
        payouts.try_pay(&root, &lines),
        Err(Ok(Error::AlreadyPaid.into()))
    );
    // The same invoice again with another sum and a new approval of two people: still refused. Another one is paid.
    for (number, amount, refused) in [(1u8, 390i128, true), (3, 400, false)] {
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
    assert_eq!(money.balance(&supplier), 440);
}
