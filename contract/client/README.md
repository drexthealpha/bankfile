# bankfile-client

Use the payout contract from your own Soroban contract, or run the real one in your tests. The contract holds a company's tokens and pays an approved list; each invoice or grant has a key, and **a key is paid once**. More than a set amount needs two people.

Not on crates.io yet. Testnet only: no outside security expert has checked it.

```toml
[dependencies]
bankfile-client = { path = "contract/client" }     # or git = "..." once this repository is public
```

## Ten lines

A supplier has a bill that a company approved for a later day, and wants to buy steel for it today. It pays the seller with the bill, at full value. If the company never approved it, has paid it already, or somebody else took it too, the seller would get nothing. So the supplier passes the bill on in the contract, once, and the company then pays the seller:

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
```

The company gives the supplier the line and the root of the list that its approvers signed, and the supplier passes them on. The seller sees codes and the amount, and learns nothing about other bills. Nobody lends, nobody takes a part, and the bill counts for all of its amount.

* **The seller is set up for one company's contract.** If the buyer could name the contract, a thief would name one of his own that says yes to everything.
* **A cancel does not stop a bill that was passed on.** The seller still waits when the company pauses all payments, when the approval ends before the bill is paid, when an approver who gave it leaves, or when the supplier moves to another address. Then the company must approve that invoice again. Until the seller has its money, the buyer still owes it.
* **Without a contract of your own:** the supplier's page in BankFile has the button "Pay my own supplier with this bill". It also has "Get paid now", where the company pays the bill before its day for what the supplier offers: `offer` and `pay_early` in [INTERFACE.md](../INTERFACE.md).

On the test network, on 30 December 2026, [a supplier paid with an approved bill](https://stellar.expert/explorer/testnet/tx/dc449653c9453b394ff6401c1f0ff798deb9787fd0ba14ff155b27d65ab58122). Refused were [the same bill a second time](https://stellar.expert/explorer/testnet/tx/e6fb89a3d284eac5b84fb9a4c8938798ce78a37117627fea833a0423b4907105), [the same bill at another seller](https://stellar.expert/explorer/testnet/tx/8efca120ea1a304d57a6bcba97c23651192fe88df39e0d1e683468635447cc4f) and [one that somebody made up](https://stellar.expert/explorer/testnet/tx/c45edb86ac876f855b64003aac3a338a379dc298283bdde06fa52f29bac4c499). Then [the company paid the bill, and the money went to the seller](https://stellar.expert/explorer/testnet/tx/39e256daf1bdf34ea2815604d40c1c3bf2f480d1c32e3d8c7e2a57408f0675f5). [The paid bill](https://stellar.expert/explorer/testnet/tx/70907a0f799f994832396585d4606f43e80d168e03de9284b1f39b619a974c53) was refused too. To play it again: [`tests/pass_on_testnet.py`](tests/pass_on_testnet.py).

[`tests/pay_once.rs`](tests/pay_once.rs) is this example with everything around it: set up the contract, let a supplier in, approve twice, pay an order with the bill, see it refused a second time, pay the bill, and see that the seller got the money and that a second payment is refused. Run it with `cargo test`.

## What is in it

* `Client`, and every type and `Error` of the contract.
* A refused `try_` call gives this contract's `Error`, so compare with `Error::AlreadyPaid`.
* Your contract does not carry the payout contract inside it: the seller builds to 2549 bytes.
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
