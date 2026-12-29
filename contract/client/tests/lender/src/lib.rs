//! A lender that a bill is signed over to. The example of the README, in ten lines.
#![no_std]
use bankfile_client::{Client, Line};
use soroban_sdk::{contract, contractimpl, token::TokenClient, Address, BytesN, Env, Symbol};

const COMPANY: Symbol = soroban_sdk::symbol_short!("COMPANY");

#[contract]
pub struct Lender;

#[contractimpl]
impl Lender {
    /// `company`: the contract whose bills this lender trusts. A borrower cannot name another one.
    pub fn __constructor(env: Env, company: Address) {
        env.storage().instance().set(&COMPANY, &company);
    }

    /// Gives the supplier the whole bill now. The company then pays the lender.
    pub fn lend(env: Env, supplier: Address, batch: BytesN<32>, bill: Line) {
        supplier.require_auth();
        let company = Client::new(&env, &env.storage().instance().get(&COMPANY).unwrap());
        let me = env.current_contract_address();
        assert!(company.assign(&batch, &bill, &me) == supplier);
        TokenClient::new(&env, &company.config().token).transfer(&me, &supplier, &bill.amount);
    }
}
