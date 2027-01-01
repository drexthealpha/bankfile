//! Carries money through companies that each have a payout contract of their own, in one transaction.
//!
//! It holds nothing, keeps nothing and has no owner. Every call that it makes is open to anybody, and each
//! company's contract checks its own approvals. If one of them refuses, nothing moved in any of them.
#![cfg_attr(target_family = "wasm", no_std)]
use bankfile_client::{Client, Line};
use soroban_sdk::{
    contract, contractimpl, contracttype, token::TokenClient, Address, BytesN, Env, MuxedAddress,
    Vec,
};

/// Bills of one company that its own approvers approved.
#[contracttype]
#[derive(Clone)]
pub struct Bills {
    pub company: Address,
    pub batch: BytesN<32>,
    pub lines: Vec<Line>,
}

#[contract]
pub struct Relay;

#[contractimpl]
impl Relay {
    /// `payer` pays the part that it keeps for the first company of `then`. Each company then pays its bills.
    pub fn run(env: Env, payer: Address, keys: Vec<BytesN<32>>, then: Vec<Bills>) {
        let first = then.first_unchecked();
        Client::new(&env, &payer).pay_part(&keys, &first.company);
        for next in then.iter() {
            Client::new(&env, &next.company).pay(&next.batch, &next.lines);
        }
    }

    /// Each company pays its bills in turn, and the first one its whole bill with every part of it. What one company
    /// gets here is there when the next one pays.
    pub fn pay_all(env: Env, bills: Vec<Bills>) {
        for next in bills.iter() {
            Client::new(&env, &next.company).pay(&next.batch, &next.lines);
        }
    }

    /// A customer pays its `invoice` to the first company of `bills`, and every bill is paid from it at once.
    /// The customer signs all of it. If one company refuses, the customer keeps its money.
    pub fn collect(
        env: Env,
        customer: Address,
        token: Address,
        invoice: MuxedAddress,
        amount: i128,
        bills: Vec<Bills>,
    ) {
        customer.require_auth();
        TokenClient::new(&env, &token).transfer(&customer, &invoice, &amount);
        Self::pay_all(env, bills);
    }

    /// How much `payer` has locked for `company` in this bill, and from which day it is paid. Zero when nothing is locked.
    pub fn locked(env: Env, payer: Address, key: BytesN<32>, company: Address) -> (i128, u64) {
        let Some(bill) = Client::new(&env, &payer)
            .set_aside(&key)
            .filter(|bill| bill.locked)
        else {
            return (0, 0);
        };
        let part = bill.parts.iter().find(|part| part.to == company);
        part.map_or((0, 0), |part| (part.amount, bill.due))
    }
}
