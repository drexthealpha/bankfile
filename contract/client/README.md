# bankfile-client

Use the payout contract from your own Soroban contract, or run the real one in your tests. The contract holds a company's tokens and pays an approved list; each invoice or grant has a key, and **a key is paid once**. More than a set amount needs two people.

Not on crates.io yet. Testnet only: no outside security expert has checked it.

```toml
[dependencies]
bankfile-client = { path = "contract/client" }     # or git = "..." once this repository is public
```

## Ten lines

A lender pays a supplier early for a bill. If the company never approved it, has paid it already, or somebody else lent on it too, the money is lost. So the supplier signs the bill over to the lender, once, and the company then pays the lender:

```rust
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
```

The company gives the supplier the line and the root of the list that its approvers signed, and the supplier passes them on. The lender sees codes and the amount, and learns nothing about other bills. It gives the whole amount and gets the same amount back.

* **The lender is set up for one company's contract.** If the borrower could name the contract, a thief would name one of his own that says yes to everything.
* **An approver can still cancel after the loan.** The lender is paid when the company approves that invoice again. A lender who needs more asks the company to promise it.

On the test network, on 29 December 2026, [a supplier got all of an approved bill](https://stellar.expert/explorer/testnet/tx/55bb41843289bc309616d330ada24d06fcf83f663a214027bb44633e2c0d670c). Refused were [the same bill a second time](https://stellar.expert/explorer/testnet/tx/38504770a65ea8794533ec76a7c09df80de42682b9e599f786435695a4476a1b), [the same bill at another lender](https://stellar.expert/explorer/testnet/tx/38cdb21ce601fb5a84ec08cf36cb363a185fafb5ea3446c79042eb402dba3116) and [one that somebody made up](https://stellar.expert/explorer/testnet/tx/f6f41ef30c85abb9c0003da7c34afe9a2d93453f1c9266a5051395958a326873). Then [the company paid the bill, and the money went to the lender](https://stellar.expert/explorer/testnet/tx/ceef6ac206be6ae744527a607c15b4587a03693e34e959d109438400f8b608ea). [A loan on the paid bill](https://stellar.expert/explorer/testnet/tx/6e199c84f17e401a2ad1c1434be862a3898477ad914185d8d3e02fc3905f3d8d) was refused too. To play it again: [`tests/lend_on_testnet.py`](tests/lend_on_testnet.py).

[`tests/pay_once.rs`](tests/pay_once.rs) is this example with everything around it: set up the contract, let a supplier in, approve twice, borrow on the bill, see a second loan refused, pay, and see that the lender got the money and that a second payment is refused. Run it with `cargo test`.

## What is in it

* `Client`, and every type and `Error` of the contract.
* A refused `try_` call gives this contract's `Error`, so compare with `Error::AlreadyPaid`.
* Your contract does not carry the payout contract inside it: the lender builds to 2377 bytes.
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
