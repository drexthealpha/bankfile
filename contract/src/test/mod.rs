//! Tests, grouped by the payment rule they check.
//! Unless a test says otherwise, every signature is accepted by the test host.

extern crate std;

use ed25519_dalek::{Signer, SigningKey};
use soroban_sdk::{
    testutils::{Address as _, Events as _, IssuerFlags, Ledger as _},
    token::{StellarAssetClient, TokenClient},
    vec,
    xdr::{self, ScVal, ToXdr as _},
    Address, Bytes, BytesN, Env, Event as _, TryFromVal, Vec,
};
use std::vec::Vec as StdVec;

use crate::{
    approvers::MAX_ALONE, merkle, BankFile, BankFileClient, Config, DataKey, Error, Line, Person,
    MAX_APPROVAL_TIME, MAX_PAUSE, MOST_PARTS,
};

const START: u64 = 1_800_000_000;
const EXPIRES: u64 = START + 3600;
const LIMIT: i128 = 1_000;
const WAIT: u64 = 60;
const WINDOW: u64 = 24 * 3600;
const FUNDS: i128 = 1_000_000;

/// Checks that a `try_` call was refused by this contract with `$error`.
macro_rules! assert_refused {
    ($call:expr, $error:expr) => {
        assert_eq!($call.err().expect("must be refused"), Ok($error))
    };
}

mod approvals;
mod approvers;
mod parts;
mod pay_once;
mod payees;
mod safety;
mod same_rules;
mod setup;
mod wallets;

/// The code that every link in these tests carries.
const CODE: u8 = 77;

/// An approver, with a page key made for this address.
fn with_page(who: &Address) -> Person {
    Person {
        address: who.clone(),
        page: page_of(who),
    }
}

fn page_of(who: &Address) -> Address {
    let env = who.env();
    let hash = env.crypto().sha256(&who.clone().to_xdr(env)).to_array();
    let page = xdr::ScAddress::Contract(xdr::ContractId(xdr::Hash(hash)));
    Address::try_from_val(env, &ScVal::Address(page)).unwrap()
}

struct Company {
    env: Env,
    contract: BankFileClient<'static>,
    token: TokenClient<'static>,
    alice: Address,
    bob: Address,
    carol: Address,
}

impl Company {
    fn new() -> Self {
        Self::with(FUNDS)
    }

    /// Two approvers let bills be passed on, up to all the money.
    fn with(funds: i128) -> Self {
        let company = Self::just_opened(funds);
        for who in [&company.alice, &company.bob] {
            for supplier in [1, 2] {
                let payee = company.hash(supplier);
                company.contract.allow_set_aside(&payee, &FUNDS, who);
            }
        }
        company
    }

    fn just_opened(funds: i128) -> Self {
        let env = Env::default();
        env.mock_all_auths();
        env.ledger().set_timestamp(START);
        let asset = env.register_stellar_asset_contract_v2(Address::generate(&env));
        asset.issuer().set_flag(IssuerFlags::RevocableFlag); // as USDC and EURC have it
        let token = asset.address();
        let [alice, bob, carol] = [(); 3].map(|_| Address::generate(&env));
        let mut people = Vec::new(&env);
        for who in [&alice, &bob, &carol] {
            people.push_back(with_page(who));
        }
        let id = env.register(BankFile, (people, token.clone(), LIMIT, WAIT, WINDOW));
        StellarAssetClient::new(&env, &token).mint(&id, &funds);
        Company {
            contract: BankFileClient::new(&env, &id),
            token: TokenClient::new(&env, &token),
            env,
            alice,
            bob,
            carol,
        }
    }

    fn hash(&self, n: u8) -> BytesN<32> {
        BytesN::from_array(&self.env, &[n; 32])
    }

    /// Lets supplier `n` in with a new address. Carol vouches, so that Alice
    /// or Bob may approve payments alone.
    fn supplier(&self, n: u8) -> Address {
        self.supplier_of(n, &self.carol)
    }

    fn supplier_of(&self, n: u8, by: &Address) -> Address {
        let address = Address::generate(&self.env);
        self.link(n, &address, by);
        address
    }

    /// `by` vouches, and the holder of the code signs for the address.
    fn link(&self, n: u8, address: &Address, by: &Address) {
        self.vouch(n, by);
        self.contract
            .link_payee(&self.hash(n), address, &self.coded(CODE, n, address));
    }

    /// `by` ordered from supplier `n` and sent the code `CODE`.
    fn vouch(&self, n: u8, by: &Address) {
        let code = SigningKey::from_bytes(&[CODE; 32]);
        let public = BytesN::from_array(&self.env, code.verifying_key().as_bytes());
        self.contract.vouch(&self.hash(n), &public, by);
    }

    /// What the holder of a code signs: pay supplier `n` at this address.
    fn coded(&self, code: u8, n: u8, address: &Address) -> BytesN<64> {
        let mut said = self.contract.address.clone().to_xdr(&self.env);
        said.append(&Bytes::from_array(&self.env, &[n; 32]));
        said.append(&address.clone().to_xdr(&self.env));
        let said: StdVec<u8> = said.iter().collect();
        let signature = SigningKey::from_bytes(&[code; 32]).sign(&said);
        BytesN::from_array(&self.env, &signature.to_bytes())
    }

    /// A line without its proof. Key and payee are given as small numbers.
    fn line(&self, key: u8, seq: u32, payee: u8, amount: i128) -> Line {
        Line {
            seq,
            ..self.joined_line(&[key], payee, amount)
        }
    }

    /// A first payment that covers several invoices.
    fn joined_line(&self, keys: &[u8], payee: u8, amount: i128) -> Line {
        let hashes: StdVec<_> = keys.iter().map(|k| self.hash(*k)).collect();
        Line {
            keys: Vec::from_slice(&self.env, &hashes),
            seq: 1,
            payee_hash: self.hash(payee),
            amount,
            due: 0,
            proof: vec![&self.env],
        }
    }

    /// Builds the hash tree, fills in the proofs and returns the root.
    fn seal(&self, lines: &mut [Line]) -> BytesN<32> {
        let mut level: StdVec<_> = lines.iter().map(|l| self.contract.line_hash(l)).collect();
        let mut place: StdVec<usize> = (0..lines.len()).collect();
        while level.len() > 1 {
            for (line, at) in lines.iter_mut().zip(place.iter_mut()) {
                if let Some(sibling) = level.get(*at ^ 1) {
                    line.proof.push_back(sibling.clone());
                }
                *at /= 2;
            }
            level = level
                .chunks(2)
                .map(|pair| match pair {
                    [a, b] => merkle::node(&self.env, a, b),
                    [odd] => odd.clone(),
                    _ => unreachable!(),
                })
                .collect();
        }
        level[0].clone()
    }

    /// Seals the lines and has Alice approve them.
    fn approved(&self, mut lines: StdVec<Line>) -> (BytesN<32>, Vec<Line>) {
        let root = self.seal(&mut lines);
        let total = lines.iter().map(|l| l.amount).sum();
        self.contract.approve(
            &root,
            &total,
            &(lines.len() as u32),
            &EXPIRES,
            &self.alice,
            &self.later(),
        );
        (root, Vec::from_slice(&self.env, &lines))
    }

    /// Pays one line in a batch of its own.
    fn pay_one(&self, line: Line) {
        let (root, lines) = self.approved(std::vec![line]);
        self.contract.pay(&root, &lines);
    }

    fn balance(&self, who: &Address) -> i128 {
        self.token.balance(who)
    }

    /// One line in a batch of its own, approved by `who`.
    fn approved_by(&self, who: &Address, key: u8, amount: i128) -> (BytesN<32>, Vec<Line>) {
        let expires = self.env.ledger().timestamp() + 3600;
        let lines = std::vec![self.line(key, 1, 1, amount)];
        let root = self.contract.line_hash(&lines[0]);
        self.contract
            .approve(&root, &amount, &1, &expires, who, &self.later());
        (root, Vec::from_slice(&self.env, &lines))
    }

    fn again(&self, root: &BytesN<32>, who: &Address) {
        let b = self.contract.batch(root).unwrap();
        self.contract
            .approve(root, &b.total, &b.count, &b.expires, who, &self.later());
    }

    /// No lines to pay together with an approval.
    fn later(&self) -> Vec<Line> {
        Vec::new(&self.env)
    }

    /// Alice and Bob ask for a change of the approvers, and the wait passes.
    fn agreed(&self, remove: Option<&Address>, add: Option<&Address>) {
        let (remove, add) = (remove.cloned(), add.map(with_page));
        for who in [&self.alice, &self.bob] {
            self.contract.request_approver_change(&remove, &add, who);
        }
        let now = self.env.ledger().timestamp();
        self.env.ledger().set_timestamp(now + WAIT);
    }

    fn change_approvers(&self, remove: Option<&Address>, add: Option<&Address>) {
        self.agreed(remove, add);
        self.contract
            .apply_approver_change(&remove.cloned(), &add.map(with_page));
    }

    fn approvers(&self) -> StdVec<Address> {
        let people = self.contract.config().people;
        people.iter().map(|p| p.address).collect()
    }
}
