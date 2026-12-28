//! A lender that asks the company's contract first. The example of the README, in ten lines.
#![no_std]
use bankfile_client::Client;
use soroban_sdk::{contract, contractimpl, token::TokenClient, Address, BytesN, Env};

#[contract]
pub struct Lender;

#[contractimpl]
impl Lender {
    /// Lends on an invoice, unless the company that owes it has paid it already.
    pub fn lend(
        env: Env,
        company: Address,
        invoice: BytesN<32>,
        token: Address,
        to: Address,
        amount: i128,
    ) {
        let paid = Client::new(&env, &company).paid(&invoice);
        assert!(paid.count == 0, "this invoice was paid already");
        TokenClient::new(&env, &token).transfer(&env.current_contract_address(), &to, &amount);
    }
}
