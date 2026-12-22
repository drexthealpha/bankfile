//! The example of the README, against the real built contract.
use bankfile_client::{Client, Error, Line, WASM};
use soroban_sdk::{
    contract, contractimpl,
    testutils::{Address as _, Ledger as _},
    token::{StellarAssetClient, TokenClient},
    vec, Address, BytesN, Env,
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
fn a_grant_is_paid_once_and_another_contract_sees_it() {
    let env = Env::default();
    env.mock_all_auths();
    env.ledger().set_timestamp(1_800_000_000);
    let [ana, ben, carla, grantee] = [(); 4].map(|_| Address::generate(&env));
    let token = env
        .register_stellar_asset_contract_v2(Address::generate(&env))
        .address();
    let approvers = vec![&env, ana.clone(), ben.clone(), carla.clone()];
    // Approvers, token, what one person may approve alone (nothing), seconds a change waits, seconds the limit counts.
    let id = env.register(WASM, (approvers, token.clone(), 0i128, 60u64, 86_400u64));
    StellarAssetClient::new(&env, &token).mint(&id, &1_000);
    let payouts = Client::new(&env, &id);
    let badge = BadgeClient::new(&env, &env.register(Badge, ()));

    let (grant, payee) = (
        BytesN::from_array(&env, &[1; 32]),
        BytesN::from_array(&env, &[2; 32]),
    );
    payouts.link_payee(&payee, &grantee, &carla);
    let line = Line {
        keys: vec![&env, grant.clone()],
        seq: 1,
        payee_hash: payee,
        amount: 400,
        proof: vec![&env],
    };
    let root = payouts.line_hash(&line); // with one line, its hash is the root
    let (lines, expires) = (vec![&env, line], env.ledger().timestamp() + 3600);

    payouts.approve(&root, &400, &1, &expires, &ana);
    assert_eq!(
        payouts.try_pay(&root, &lines),
        Err(Ok(Error::SecondApprovalNeeded.into()))
    );
    assert!(!badge.earned(&id, &grant));
    payouts.approve(&root, &400, &1, &expires, &ben);
    payouts.pay(&root, &lines);
    assert!(badge.earned(&id, &grant));
    assert_eq!(
        payouts.try_pay(&root, &lines),
        Err(Ok(Error::AlreadyPaid.into()))
    );
    assert_eq!(TokenClient::new(&env, &token).balance(&grantee), 400);
}
