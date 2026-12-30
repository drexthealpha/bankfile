//! A seller that takes an approved bill as payment. The example of the README, in ten lines.
#![no_std]
use bankfile_client::{Client, Line};
use soroban_sdk::{contract, contractimpl, Address, BytesN, Env};

#[contract]
pub struct Seller;

#[contractimpl]
impl Seller {
    /// `company`: the contract whose bills this seller takes. A buyer cannot name another one.
    /// `wallet`: where the seller is paid.
    pub fn __constructor(env: Env, company: Address, wallet: Address) {
        env.storage().instance().set(&0, &(company, wallet));
    }

    /// The buyer pays its order with a bill that the company owes it, at full value.
    pub fn pay_order(env: Env, buyer: Address, order: u32, batch: BytesN<32>, bill: Line) {
        buyer.require_auth();
        let (company, wallet): (Address, Address) = env.storage().instance().get(&0).unwrap();
        assert!(Client::new(&env, &company).assign(&batch, &bill, &wallet) == buyer);
        env.storage()
            .persistent()
            .set(&(buyer, order), &bill.amount);
    }

    /// How much was paid for an order.
    pub fn paid(env: Env, buyer: Address, order: u32) -> i128 {
        env.storage().persistent().get(&(buyer, order)).unwrap_or(0)
    }
}
