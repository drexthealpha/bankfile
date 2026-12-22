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

#[test]
fn rule5_a_payee_can_be_a_contract_wallet() {
    let mut c = Company::new();
    // Real signatures: the approver and the supplier are both contract wallets.
    let approver = Wallet::new(&c.env, 1);
    let supplier = Wallet::new(&c.env, 2);
    let id = c.env.register(
        BankFile,
        (
            vec![&c.env, approver.address.clone(), c.alice.clone()],
            c.token.address.clone(),
            LIMIT,
            WAIT,
            WINDOW,
        ),
    );
    StellarAssetClient::new(&c.env, &c.token.address).mint(&id, &FUNDS);
    c.contract = BankFileClient::new(&c.env, &id);

    let payee_hash = c.hash(1);
    let args: Vec<Val> = (&payee_hash, &supplier.address, &approver.address).into_val(&c.env);
    let sign = |wallet: &Wallet, key| wallet.sign(&c, "link_payee", args.clone(), key);
    let by_approver = sign(&approver, &approver.key);
    let link = || {
        c.contract
            .try_link_payee(&payee_hash, &supplier.address, &approver.address)
    };

    // No signature from the wallet, then one made with a wrong key.
    c.env.set_auths(core::slice::from_ref(&by_approver));
    assert!(link().is_err());
    c.env
        .set_auths(&[by_approver.clone(), sign(&supplier, &approver.key)]);
    assert!(link().is_err());
    assert_eq!(c.contract.payee(&payee_hash), None);

    // The wallet's own __check_auth accepts its real key.
    c.env
        .set_auths(&[by_approver, sign(&supplier, &supplier.key)]);
    assert!(link().is_ok());
    assert_eq!(
        c.contract.payee(&payee_hash),
        Some(supplier.address.clone())
    );

    c.env.mock_all_auths();
    c.pay_one(c.line(10, 1, 1, 300));
    assert_eq!(c.balance(&supplier.address), 300);
}
