# bankfile-client

Use the payout contract from your own Soroban contract, or run the real one in your tests. The contract holds a company's tokens and pays an approved list; each invoice, salary or grant has a key, and **a key is paid once**. More than a set amount needs two people.

Not on crates.io yet. Testnet only: no outside security expert has checked it.

```toml
[dependencies]
bankfile-client = { path = "contract/client" }     # or git = "..." once this repository is public
```

## Ten lines

A lender pays a supplier early for an invoice. If the company paid it already, the loan is lost. The lender's contract asks ours first:

```rust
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
```

`invoice` is the code of the invoice (its key). Only the company can make it, so the supplier asks the company for it and passes it on. The lender learns whether that invoice was paid, and nothing about others. It does not learn that the invoice is genuine.

On the test network, on 28 December 2026, [this lender lent on a code that was never paid](https://stellar.expert/explorer/testnet/tx/cad6fde532c06c4e6d5dd0b0fc693719d33506ee2a9045d8d17039c244e7632f) and [was refused on the paid invoice of the main README](https://stellar.expert/explorer/testnet/tx/d8b1922e7cefb8269bd5a62efe6607f96c63d9557e57bbcd7c46e25a414d10d2). The unpaid code was made up for this run. To play it again: [`tests/lend_on_testnet.py`](tests/lend_on_testnet.py).

[`tests/pay_once.rs`](tests/pay_once.rs) is this example with everything around it: set up the contract, let a supplier in, borrow on an invoice, approve twice, pay, and see a second payment and a second loan refused. Run it with `cargo test`.

## What is in it

* `Client`, and every type and `Error` of the contract.
* A refused `try_` call gives this contract's `Error`, so compare with `Error::AlreadyPaid`.
* Your contract does not carry the payout contract inside it: the lender builds to 1353 bytes.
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
