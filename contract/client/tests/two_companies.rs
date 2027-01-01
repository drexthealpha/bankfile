//! Two companies, two contracts, nothing in common but the money: what the first one locked for the second
//! pays the second one's own supplier in the same transaction.
use bankfile_client::{Client, Error, Line, Person, WASM};
use ed25519_dalek::{Signer, SigningKey};
use soroban_sdk::{
    testutils::{Address as _, Ledger as _},
    token::{StellarAssetClient, TokenClient},
    vec,
    xdr::ToXdr,
    Address, BytesN, Env,
};

#[path = "../../relay/src/lib.rs"]
mod relay;
use relay::{Bills, Relay, RelayClient};

const NOW: u64 = 1_800_000_000;
const DAY: u64 = 86_400;

struct Company<'a> {
    at: Address,
    contract: Client<'a>,
    ana: Address,
    ben: Address,
    carla: Address,
}

impl Company<'_> {
    fn new(env: &Env, token: &Address) -> Self {
        let [ana, ben, carla] = [(); 3].map(|_| Address::generate(env));
        let mut people = vec![env];
        for who in [&ana, &ben, &carla] {
            people.push_back(Person {
                address: who.clone(),
                page: Address::generate(env),
            });
        }
        let at = env.register(WASM, (people, token.clone(), 0i128, 60u64, DAY));
        Company {
            contract: Client::new(env, &at),
            at,
            ana,
            ben,
            carla,
        }
    }

    /// Lets a supplier in, and two people approve one bill of it.
    fn bill(
        &self,
        env: &Env,
        n: u8,
        supplier: &Address,
        amount: i128,
        due: u64,
    ) -> (BytesN<32>, Line) {
        let payee = BytesN::from_array(env, &[n; 32]);
        let code = SigningKey::from_bytes(&[n; 32]);
        self.contract.vouch(
            &payee,
            &BytesN::from_array(env, code.verifying_key().as_bytes()),
            &self.carla,
        );
        let mut said = self.at.clone().to_xdr(env);
        said.append(payee.as_ref());
        said.append(&supplier.clone().to_xdr(env));
        let said: std::vec::Vec<u8> = said.iter().collect();
        self.contract.link_payee(
            &payee,
            supplier,
            &BytesN::from_array(env, &code.sign(&said).to_bytes()),
        );
        let line = Line {
            keys: vec![env, BytesN::from_array(env, &[n + 100; 32])],
            seq: 1,
            payee_hash: payee.clone(),
            amount,
            due,
            proof: vec![env],
        };
        let root = self.contract.line_hash(&line);
        for who in [&self.ana, &self.ben] {
            self.contract
                .approve(&root, &amount, &1, &(NOW + 90 * DAY), who, &vec![env]);
            self.contract.allow_set_aside(&payee, &amount, who);
        }
        (root, line)
    }
}

#[test]
fn a_part_locked_by_one_company_pays_the_supplier_of_the_next() {
    let env = Env::default();
    env.mock_all_auths();
    env.ledger().set_timestamp(NOW);
    let token = env
        .register_stellar_asset_contract_v2(Address::generate(&env))
        .address();
    let money = TokenClient::new(&env, &token);
    let (first, second) = (Company::new(&env, &token), Company::new(&env, &token));
    let relay = RelayClient::new(&env, &env.register(Relay, ()));
    let [steel, ore, stranger] = [(); 3].map(|_| Address::generate(&env));
    let day = NOW + 30 * DAY;
    StellarAssetClient::new(&env, &token).mint(&first.at, &800);

    // The first company owes Steel 800. Steel owes the second company 500, and that one owes Ore 300.
    let (root, bill) = first.bill(&env, 1, &steel, 800, day);
    let (batch, line) = second.bill(&env, 2, &ore, 300, day);
    first.contract.assign(&root, &bill, &second.at, &500);
    let key = bill.keys.get_unchecked(0);
    assert_eq!(relay.locked(&first.at, &key, &second.at), (500, day));
    assert_eq!(relay.locked(&first.at, &key, &stranger), (0, 0));
    assert_eq!(money.balance(&second.at), 0); // it has nothing yet
    let then = vec![
        &env,
        Bills {
            company: second.at.clone(),
            batch: batch.clone(),
            lines: vec![&env, line.clone()],
        },
    ];

    // Before the day it is refused.
    assert!(relay.try_run(&first.at, &bill.keys, &then).is_err());
    // The first company cancels, and its approvers leave the bill. The part stays.
    first.contract.cancel(&root, &first.ana);
    env.ledger().set_timestamp(day);
    env.set_auths(&[]); // nobody signs: anybody may carry the money on
    relay.run(&first.at, &bill.keys, &then);
    assert_eq!(
        [&ore, &second.at, &steel].map(|who| money.balance(who)),
        [300, 200, 0]
    );
    assert!(relay.try_run(&first.at, &bill.keys, &then).is_err()); // once
    assert_eq!(
        second.contract.try_pay(&batch, &vec![&env, line]),
        Err(Ok(Error::AlreadyPaid))
    );
}

#[test]
fn when_the_next_company_refuses_nothing_moves_in_the_first() {
    let env = Env::default();
    env.mock_all_auths();
    env.ledger().set_timestamp(NOW);
    let token = env
        .register_stellar_asset_contract_v2(Address::generate(&env))
        .address();
    let money = TokenClient::new(&env, &token);
    let (first, second) = (Company::new(&env, &token), Company::new(&env, &token));
    let relay = RelayClient::new(&env, &env.register(Relay, ()));
    let [steel, ore] = [(); 2].map(|_| Address::generate(&env));
    StellarAssetClient::new(&env, &token).mint(&first.at, &800);
    let (root, bill) = first.bill(&env, 1, &steel, 800, NOW);
    let (batch, line) = second.bill(&env, 2, &ore, 300, NOW);
    first.contract.assign(&root, &bill, &second.at, &500);
    second.contract.cancel(&batch, &second.ana);
    let then = vec![
        &env,
        Bills {
            company: second.at.clone(),
            batch,
            lines: vec![&env, line],
        },
    ];
    assert!(relay.try_run(&first.at, &bill.keys, &then).is_err());
    assert_eq!(
        [&first.at, &second.at, &ore].map(|who| money.balance(who)),
        [800, 0, 0]
    );
    // The second company is not harmed: its part is still there, and anybody can send it alone.
    first.contract.pay_part(&bill.keys, &second.at);
    assert_eq!(money.balance(&second.at), 500);
}

#[test]
fn a_whole_bill_and_the_next_companys_bill_are_paid_in_one_call() {
    let env = Env::default();
    env.mock_all_auths();
    env.ledger().set_timestamp(NOW);
    let token = env
        .register_stellar_asset_contract_v2(Address::generate(&env))
        .address();
    let money = TokenClient::new(&env, &token);
    let (first, second) = (Company::new(&env, &token), Company::new(&env, &token));
    let relay = RelayClient::new(&env, &env.register(Relay, ()));
    let [steel, ore] = [(); 2].map(|_| Address::generate(&env));
    StellarAssetClient::new(&env, &token).mint(&first.at, &800);
    let (root, bill) = first.bill(&env, 1, &steel, 800, NOW);
    let (batch, line) = second.bill(&env, 2, &ore, 300, NOW);
    first.contract.assign(&root, &bill, &second.at, &500);
    let ours = Bills {
        company: first.at.clone(),
        batch: root,
        lines: vec![&env, bill],
    };
    let theirs = Bills {
        company: second.at.clone(),
        batch,
        lines: vec![&env, line],
    };
    env.set_auths(&[]);
    // The other way round the second company has nothing yet, so nothing moves in either.
    let wrong = vec![&env, theirs.clone(), ours.clone()];
    assert!(relay.try_pay_all(&wrong).is_err());
    assert_eq!(money.balance(&first.at), 800);
    relay.pay_all(&vec![&env, ours, theirs]);
    assert_eq!(
        [&first.at, &steel, &second.at, &ore].map(|who| money.balance(who)),
        [0, 300, 200, 300]
    );
}

#[test]
fn one_payment_of_a_customer_pays_everybody_below_or_nobody() {
    let env = Env::default();
    env.mock_all_auths();
    env.ledger().set_timestamp(NOW);
    let token = env
        .register_stellar_asset_contract_v2(Address::generate(&env))
        .address();
    let money = TokenClient::new(&env, &token);
    let (first, second) = (Company::new(&env, &token), Company::new(&env, &token));
    let relay = RelayClient::new(&env, &env.register(Relay, ()));
    let [customer, steel, ore] = [(); 3].map(|_| Address::generate(&env));
    StellarAssetClient::new(&env, &token).mint(&customer, &1000);
    // Nobody has money yet. The part waits, and no money is locked.
    let (root, bill) = first.bill(&env, 1, &steel, 800, 0);
    let (batch, line) = second.bill(&env, 2, &ore, 300, 0);
    first
        .contract
        .assign_waiting(&root, &bill, &second.at, &500);
    let bills = vec![
        &env,
        Bills {
            company: first.at.clone(),
            batch: root,
            lines: vec![&env, bill],
        },
        Bills {
            company: second.at.clone(),
            batch: batch.clone(),
            lines: vec![&env, line],
        },
    ];
    let held = || [&customer, &first.at, &steel, &second.at, &ore].map(|who| money.balance(who));
    let pay = |to: &Address, amount| relay.try_collect(&customer, &token, to, &amount, &bills);

    assert!(pay(&first.at, 799).is_err()); // too little for the bill
    env.set_auths(&[]);
    assert!(pay(&first.at, 1000).is_err()); // the customer did not sign
    env.mock_all_auths();
    second.contract.cancel(&batch, &second.ana);
    assert!(pay(&first.at, 1000).is_err()); // one company refuses
    assert_eq!(held(), [1000, 0, 0, 0, 0]);

    let expires = NOW + 90 * DAY;
    for who in [&second.ana, &second.ben] {
        second
            .contract
            .approve(&batch, &300, &1, &expires, who, &vec![&env]);
    }
    assert!(pay(&first.at, 1000).is_ok());
    assert_eq!(held(), [0, 200, 300, 200, 300]);
    StellarAssetClient::new(&env, &token).mint(&customer, &1000);
    assert!(pay(&first.at, 1000).is_err()); // a bill is paid once
    assert_eq!(money.balance(&customer), 1000);
}

#[test]
fn one_contract_is_enough_for_the_whole_chain() {
    let env = Env::default();
    env.mock_all_auths();
    env.ledger().set_timestamp(NOW);
    let token = env
        .register_stellar_asset_contract_v2(Address::generate(&env))
        .address();
    let money = TokenClient::new(&env, &token);
    let you = Company::new(&env, &token);
    let relay = RelayClient::new(&env, &env.register(Relay, ()));
    let [customer, steel, ore, mine, power, cable] = [(); 6].map(|_| Address::generate(&env));
    StellarAssetClient::new(&env, &token).mint(&customer, &1000);
    let (root, bill) = you.bill(&env, 1, &steel, 800, 0);
    you.contract.assign_waiting(&root, &bill, &ore, &500);
    you.contract.pass_on(&bill.keys, &ore, &mine, &400);
    you.contract.pass_on(&bill.keys, &mine, &power, &250);
    you.contract.pass_on(&bill.keys, &power, &cable, &200);
    let bills = vec![
        &env,
        Bills {
            company: you.at.clone(),
            batch: root,
            lines: vec![&env, bill],
        },
    ];
    let held =
        || [&customer, &you.at, &steel, &ore, &mine, &power, &cable].map(|who| money.balance(who));
    assert!(relay
        .try_collect(&customer, &token, &you.at, &799, &bills)
        .is_err());
    assert_eq!(held(), [1000, 0, 0, 0, 0, 0, 0]);
    relay.collect(&customer, &token, &you.at, &1000, &bills);
    assert_eq!(held(), [0, 200, 300, 100, 150, 50, 200]);
}
