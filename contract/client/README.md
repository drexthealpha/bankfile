# bankfile-client

Use the payout contract from your own Soroban contract, or run the real one in your tests. The contract holds a company's tokens and pays an approved list; each invoice or grant has a key, and **a key is paid once**. More than a set amount needs two people.

Not on crates.io yet. Testnet only: no outside security expert has checked it.

```toml
[dependencies]
bankfile-client = { path = "contract/client" }     # or git = "..." once this repository is public
```

## Ten lines

A supplier has a bill that a company approved for a later day, and wants to buy steel for it today. It pays the seller with a part of the bill, at full value, and can pay others with the rest. If the company never approved it, has paid it already, or used it for somebody else, the seller would get nothing. So the supplier promises that part in the contract, and the company then pays it to the seller:

```rust
#[contract]
pub struct Seller;

#[contractimpl]
impl Seller {
    /// `company`: the contract whose bills this seller takes. A buyer cannot name another one.
    /// `wallet`: where the seller is paid.
    pub fn __constructor(env: Env, company: Address, wallet: Address) {
        env.storage().instance().set(&0, &(company, wallet));
    }

    /// The buyer pays `amount` for its order, with a bill that the company owes it.
    pub fn pay_order(
        env: Env,
        buyer: Address,
        order: u32,
        batch: BytesN<32>,
        bill: Line,
        amount: i128,
    ) {
        buyer.require_auth();
        let (company, wallet): (Address, Address) = env.storage().instance().get(&0).unwrap();
        assert!(Client::new(&env, &company).assign(&batch, &bill, &wallet, &amount) == buyer);
        env.storage().persistent().set(&(buyer, order), &amount);
    }

    /// How much was paid for an order.
    pub fn paid(env: Env, buyer: Address, order: u32) -> i128 {
        env.storage().persistent().get(&(buyer, order)).unwrap_or(0)
    }
}
```

The company gives the supplier the line and the root of the list that its approvers signed, and the supplier passes them on. The seller sees codes and the amount, and learns nothing about other bills. Nobody lends, and every part counts for all of its amount.

* **The seller is set up for one company's contract.** If the buyer could name the contract, a thief would name one of his own that says yes to everything.
* **Nothing that the company or the supplier changes afterwards takes the bill away:** not a cancel, not the end of the approval, not an approver who leaves, not a supplier who moves.
* **The money is set aside at once.** If the company's contract does not hold it, `assign` is refused. The same when two approvers have not allowed so much to be set aside (`allow_set_aside`). After that the company cannot use it for another bill or take it out. The view `set_aside` shows the parts, and the bill itself says from which day it is paid (`due`).
* **The seller can pay on with its part.** `pass_on` gives some or all of it to somebody else, at full value, signed by the seller's wallet alone. That one can do the same.
* **What can still make the seller wait:** a pause of all payments, until 7 days after the bill's day at most, or a wallet of its own that is closed to the token. From the bill's day on anybody can call `pay_part`, which pays one part alone, also when the company has no money for the rest of the bill. Until the seller has its money, the buyer still owes it.
* **Without a contract of your own:** the supplier's page in BankFile has the button "Pay my own supplier with this bill". It also has "Get paid now", where the company pays the bill before its day for what the supplier offers: `offer` and `pay_early` in [INTERFACE.md](../INTERFACE.md).

On the test network, on 30 December 2026, [a supplier paid 25 with an approved bill of 40](https://stellar.expert/explorer/testnet/tx/8eb5548bd8f43bd856f8527b1ffdd2d8fa7bba13350093d1a47f2b48fbc5dcf5). Refused were [25 once more](https://stellar.expert/explorer/testnet/tx/e69f2a5156d050f1c0bcea6dc5178457f0d0c38ce4bc8dd1f90e83dc37424924), [16 at another seller](https://stellar.expert/explorer/testnet/tx/85d21fab336eb72f6dd0d0803a494a9fdf0f6ac53f57ead174b28fa6e200d6b2), where 15 was left, and [a bill that somebody made up](https://stellar.expert/explorer/testnet/tx/05a2d0d36179afcd0318a530743d4e6e5b148cf484963bf31c7da1fadfa575a6). It paid the other seller [10](https://stellar.expert/explorer/testnet/tx/297643c31afe02b726efc99ab712fd5e1b6345a188f5a8d5f85f4060d10d4f24). The first seller paid [15 of its 25 to a third company](https://stellar.expert/explorer/testnet/tx/c23fd08d869b7a896ebd407a797e07b4419bf82da7726991d0206f5985c7a98f), which got them [alone](https://stellar.expert/explorer/testnet/tx/630a1c45a05323a333d3a23364b8ca31f103f8f4f45f7cb37888440b56a69fe2). Then [the company paid the bill](https://stellar.expert/explorer/testnet/tx/d26092bef7545bbe6fc2dd211c0bb4c21dc866789f655ca5365cd3df141e9d54): 10 and 10 to the two sellers, and 5 to the supplier. [The paid bill](https://stellar.expert/explorer/testnet/tx/a6b52f11588c9b06751b55f2645693283097510cc054ca911bc34923dc967e95) was refused too. To play it again: [`tests/pass_on_testnet.py`](tests/pass_on_testnet.py).

[`tests/pay_once.rs`](tests/pay_once.rs) is this example with everything around it: set up the contract, let a supplier in, approve twice, pay an order with the bill, see that more than what is left is refused, pay another seller with the rest, pay a third company with a part of a part, pay the bill, and see that everybody got the right money and that a second payment is refused. Run it with `cargo test`.

## What is in it

* `Client`, and every type and `Error` of the contract.
* A refused `try_` call gives this contract's `Error`, so compare with `Error::AlreadyPaid`.
* Your contract does not carry the payout contract inside it: the seller builds to 2618 bytes.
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
