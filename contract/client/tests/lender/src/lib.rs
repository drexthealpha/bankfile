//! A lender that asks the company's contract first. The example of the README, in ten lines.
#![no_std]
use bankfile_client::{Client, Line};
use soroban_sdk::{contract, contractimpl, token::TokenClient, Address, BytesN, Env};

#[contract]
pub struct Lender;

#[contractimpl]
impl Lender {
    /// Lends on a bill that the company approved and has not paid yet. Only its supplier gets the money.
    pub fn lend(
        env: Env,
        company: Address,
        batch: BytesN<32>,
        bill: Line,
        token: Address,
        amount: i128,
    ) {
        assert!(amount <= bill.amount, "more than the bill");
        let supplier = Client::new(&env, &company).will_pay(&batch, &bill);
        let supplier = supplier.expect("not approved, or paid already");
        TokenClient::new(&env, &token).transfer(
            &env.current_contract_address(),
            &supplier,
            &amount,
        );
    }
}
