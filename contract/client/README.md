# bankfile-client

Use the payout contract from your own Soroban contract, or run the real one in your tests. The contract holds a company's tokens and pays an approved list; each invoice or grant has a key, and **a key is paid once**. More than a set amount needs two people.

Not on crates.io yet. Testnet only: no outside security expert has checked it.

```toml
[dependencies]
bankfile-client = { path = "contract/client" }     # or git = "..." once this repository is public
```

## Ten lines

A lender pays a supplier early for a bill. If the company has paid it already, or never approved it, the loan is lost. The lender's contract asks ours first:

```rust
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
        TokenClient::new(&env, &token).transfer(&env.current_contract_address(), &supplier, &amount);
    }
}
```

The company gives the supplier the line and the root of the list that its approvers signed, and the supplier passes them on. A bill that somebody made up is in no such list. The lender sees codes and the amount, and learns nothing about other bills. The lender must know which contract is the company's, and an approver can still cancel after the loan.

On the test network, on 29 December 2026, [this lender lent on an approved bill](https://stellar.expert/explorer/testnet/tx/abbfe61e4cb24dfa4855b35885ad7aedf10fcbc01fd5232616da05bdbf56af63), [refused one that was made up](https://stellar.expert/explorer/testnet/tx/80eaad0097f07fd143feb685f31ec095e370d954281c2b92e7243eb86ddfa9d0), and [refused the first one](https://stellar.expert/explorer/testnet/tx/347ea01b4e4832e23d813c9f38bb03a2b7c919c25b269ee1cb93ab0ca414cb8e) after [the company had paid it](https://stellar.expert/explorer/testnet/tx/d8b8926846159ab37cade75a3453598115c5febc5da9a923ac185c22fb143297). To play it again: [`tests/lend_on_testnet.py`](tests/lend_on_testnet.py).

[`tests/pay_once.rs`](tests/pay_once.rs) is this example with everything around it: set up the contract, let a supplier in, approve twice, borrow on the bill, pay, and see a second payment and a second loan refused. Run it with `cargo test`.

## What is in it

* `Client`, and every type and `Error` of the contract.
* A refused `try_` call gives this contract's `Error`, so compare with `Error::AlreadyPaid`.
* Your contract does not carry the payout contract inside it: the lender builds to 1862 bytes.
* `WASM`, the built contract, for `env.register(WASM, (...))` in tests. The crate does not compile when the file is not the one whose SHA-256 is written in `src/lib.rs`.

It is made for soroban-sdk 30 (tested with 30.0.0). Use version 30 in your own `Cargo.toml` too: with another one the two `Env` types do not match. Build your contract with `stellar contract build`, from version 30 or newer of the Stellar command line tool.

Every function, error and hash is explained in [INTERFACE.md](../INTERFACE.md).

## From Python, in ten lines

A script or a server is not a contract, so it uses the small Python client: `pip install ./contract/testnet`.

```python
import os
from pathlib import Path
from bankfile_client import Testnet
from payouts import Payouts, Refused
from stellar_sdk import Keypair

ana, ben, carla, runner, grantee = [Keypair.random() for _ in range(5)]
Testnet().fund(ana, ben, carla, runner, grantee)                     # free test money
p = Payouts.create(Path("contract/wasm/bankfile.wasm").read_bytes(), "My fund", os.urandom(32), runner, [ana, ben, carla])
p.fund(100 * 10**7, runner)
p.link("grantee 1", grantee, carla)                                  # carla vouches, the grantee signs
plan = p.plan([("grantee 1", "GRANT-14", 5 * 10**7)])
p.approve(plan, ana)
p.approve(plan, ben)
print("paid", p.pay(plan))
try:
    p.pay(plan)
except Refused as e:
    print("again:", e.name)                                          # AlreadyPaid
```

* **Keep the 32 secret bytes and the contract's address.** With other bytes a paid grant looks new. This example throws them away.
* Amounts are the token's smallest units. A Stellar asset has 7 decimals, so cents x 100000.
* It is for testnet and for scripts that hold the keys. When people sign in their own wallets, use the steps in [`bankfile_client.py`](../testnet/bankfile_client.py).
