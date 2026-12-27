//! Suppliers and approvers whose wallet is a contract, with real signatures.

use ed25519_dalek::{Signer, SigningKey};
use soroban_sdk::{
    xdr::{
        self, HashIdPreimage, HashIdPreimageSorobanAuthorization, InvokeContractArgs, Limits,
        ScVal, SorobanAddressCredentials, SorobanAuthorizationEntry, SorobanAuthorizedFunction,
        SorobanAuthorizedInvocation, SorobanCredentials, VecM, WriteXdr,
    },
    IntoVal, TryFromVal, Val,
};
use test_wallet::TestWallet;

use super::*;

/// A contract wallet and the key that controls it.
struct Wallet {
    address: Address,
    key: SigningKey,
}

impl Wallet {
    fn new(env: &Env, seed: u8) -> Self {
        let key = SigningKey::from_bytes(&[seed; 32]);
        let owner = BytesN::from_array(env, key.verifying_key().as_bytes());
        Wallet {
            address: env.register(TestWallet, (owner,)),
            key,
        }
    }

    /// Signs one contract call the way a real wallet does, using `key`.
    fn sign(
        &self,
        c: &Company,
        name: &str,
        args: Vec<Val>,
        key: &SigningKey,
    ) -> SorobanAuthorizationEntry {
        let args: StdVec<ScVal> = args
            .iter()
            .map(|v| ScVal::try_from_val(&c.env, &v).unwrap())
            .collect();
        let invocation = SorobanAuthorizedInvocation {
            function: SorobanAuthorizedFunction::ContractFn(InvokeContractArgs {
                contract_address: (&c.contract.address).into(),
                function_name: name.try_into().unwrap(),
                args: args.try_into().unwrap(),
            }),
            sub_invocations: VecM::default(),
        };
        let nonce = 7;
        let signature_expiration_ledger = c.env.ledger().sequence() + 100;
        let preimage = HashIdPreimage::SorobanAuthorization(HashIdPreimageSorobanAuthorization {
            network_id: xdr::Hash(c.env.ledger().network_id().to_array()),
            nonce,
            signature_expiration_ledger,
            invocation: invocation.clone(),
        });
        let bytes = preimage.to_xdr(Limits::none()).unwrap();
        let payload = c
            .env
            .crypto()
            .sha256(&soroban_sdk::Bytes::from_slice(&c.env, &bytes));
        let signature = key.sign(&payload.to_array()).to_bytes();
        SorobanAuthorizationEntry {
            credentials: SorobanCredentials::Address(SorobanAddressCredentials {
                address: (&self.address).into(),
                nonce,
                signature_expiration_ledger,
                signature: ScVal::Bytes(signature.to_vec().try_into().unwrap()),
            }),
            root_invocation: invocation,
        }
    }
}

/// A company whose approver Ann has real keys: one in the wallet, one in the company's page.
fn with_real_keys() -> (Company, Wallet, Wallet) {
    let mut c = Company::new();
    let (wallet, page) = (Wallet::new(&c.env, 1), Wallet::new(&c.env, 2));
    let ann = Person {
        address: wallet.address.clone(),
        page: page.address.clone(),
    };
    let people = vec![&c.env, ann, with_page(&c.alice), with_page(&c.carol)];
    let settings = (people, c.token.address.clone(), LIMIT, WAIT, WINDOW);
    let id = c.env.register(BankFile, settings);
    StellarAssetClient::new(&c.env, &c.token.address).mint(&id, &FUNDS);
    c.contract = BankFileClient::new(&c.env, &id);
    (c, wallet, page)
}

#[test]
fn rule5_a_payee_can_be_a_contract_wallet() {
    let (c, _, _) = with_real_keys();
    let supplier = Wallet::new(&c.env, 3);
    c.vouch(1, &c.carol);
    let payee_hash = c.hash(1);
    let code = c.coded(CODE, 1, &supplier.address);
    let args: Vec<Val> = (&payee_hash, &supplier.address, &code).into_val(&c.env);
    let link = |key: &SigningKey| {
        let signed = supplier.sign(&c, "link_payee", args.clone(), key);
        c.env.set_auths(&[signed]);
        c.contract
            .try_link_payee(&payee_hash, &supplier.address, &code)
    };
    assert!(link(&SigningKey::from_bytes(&[9; 32])).is_err());
    assert_eq!(c.contract.payee(&payee_hash), None);
    // The wallet's own __check_auth accepts its real key.
    assert!(link(&supplier.key).is_ok());
    c.env.mock_all_auths();
    c.pay_one(c.line(10, 1, 1, 300));
    assert_eq!(c.balance(&supplier.address), 300);
}

/// A thief changed the page on the company's server, and Ann signs what her wallet shows her there.
#[test]
fn rule4_a_signature_from_another_page_is_worth_nothing() {
    let (c, wallet, page) = with_real_keys();
    let root = c.hash(50);
    let args: Vec<Val> = (&root, 5i128, 1u32, EXPIRES, &wallet.address).into_val(&c.env);
    let sign = |who: &Wallet, key| who.sign(&c, "approve", args.clone(), key);
    let approve = |signed: &[SorobanAuthorizationEntry]| {
        c.env.set_auths(signed);
        c.contract
            .try_approve(&root, &5, &1, &EXPIRES, &wallet.address, &c.later())
    };
    let by_wallet = sign(&wallet, &wallet.key);
    assert!(approve(core::slice::from_ref(&by_wallet)).is_err());
    assert!(approve(&[by_wallet.clone(), sign(&page, &wallet.key)]).is_err());
    assert_eq!(c.contract.batch(&root), None);
    assert!(approve(&[by_wallet, sign(&page, &page.key)]).is_ok());
}

/// The second approval and the payment in one step.
#[test]
fn rule4_the_approval_that_completes_a_batch_can_pay_it() {
    let c = Company::new();
    let supplier = c.supplier(1);
    let lines = vec![&c.env, c.line(10, 1, 1, LIMIT + 1)];
    let root = c.contract.line_hash(&lines.first_unchecked());
    let approve = |who: &Address| {
        c.contract
            .try_approve(&root, &(LIMIT + 1), &1, &EXPIRES, who, &lines)
    };
    assert_refused!(approve(&c.alice), Error::SecondApprovalNeeded);
    assert_eq!(c.contract.batch(&root), None);
    c.contract
        .approve(&root, &(LIMIT + 1), &1, &EXPIRES, &c.alice, &c.later());
    assert!(approve(&c.bob).is_ok());
    assert_eq!(c.balance(&supplier), LIMIT + 1);
    assert_refused!(c.contract.try_pay(&root, &lines), Error::AlreadyPaid);
}
