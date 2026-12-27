//! The example of the README, against the real built contract. It pays no invoices: a school pays a scholarship once
//! for each student and term, and another contract sees that it did.
use bankfile_client::{Client, Error, Line, Person, WASM};
use ed25519_dalek::{Signer, SigningKey};
use soroban_sdk::{
    contract, contractimpl,
    testutils::{Address as _, Ledger as _},
    token::{StellarAssetClient, TokenClient},
    vec,
    xdr::ToXdr,
    Address, BytesN, Env,
};

// ---- The ten lines of the README ----

#[contract]
pub struct Badge;

#[contractimpl]
impl Badge {
    /// True once the payout contract has paid this grant.
    pub fn earned(env: Env, payouts: Address, grant: BytesN<32>) -> bool {
        Client::new(&env, &payouts).paid(&grant).count > 0
    }
}

// ---- The test ----

#[test]
fn a_scholarship_is_paid_once_a_term_and_another_contract_sees_it() {
    let env = Env::default();
    env.mock_all_auths();
    env.ledger().set_timestamp(1_800_000_000);
    let [ana, ben, carla, grantee] = [(); 4].map(|_| Address::generate(&env));
    let token = env
        .register_stellar_asset_contract_v2(Address::generate(&env))
        .address();
    // Each person signs with a wallet and with the key of the school's own page.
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
    let badge = BadgeClient::new(&env, &env.register(Badge, ()));

    let (grant, payee) = (
        BytesN::from_array(&env, &[1; 32]),
        BytesN::from_array(&env, &[2; 32]),
    );
    // Carla knows the student and sends a code. Who has it says where to pay.
    let code = SigningKey::from_bytes(&[7; 32]);
    let public = BytesN::from_array(&env, code.verifying_key().as_bytes());
    payouts.vouch(&payee, &public, &carla);
    let mut said = id.clone().to_xdr(&env);
    said.append(payee.as_ref());
    said.append(&grantee.clone().to_xdr(&env));
    let said: std::vec::Vec<u8> = said.iter().collect();
    let signature = BytesN::from_array(&env, &code.sign(&said).to_bytes());
    payouts.link_payee(&payee, &grantee, &signature);
    let line = Line {
        keys: vec![&env, grant.clone()],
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
    assert!(!badge.earned(&id, &grant));
    payouts.approve(&root, &400, &1, &expires, &ben, &vec![&env]);
    payouts.pay(&root, &lines);
    assert!(badge.earned(&id, &grant));
    assert_eq!(
        payouts.try_pay(&root, &lines),
        Err(Ok(Error::AlreadyPaid.into()))
    );
    // The same term again with another sum and a new approval of two people: still refused. The next term is paid.
    for (term, amount, refused) in [(1u8, 300i128, true), (3, 400, false)] {
        let line = Line {
            keys: vec![&env, BytesN::from_array(&env, &[term; 32])],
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
    assert_eq!(TokenClient::new(&env, &token).balance(&grantee), 800);
}
