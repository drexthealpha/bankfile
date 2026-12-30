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
* **Nothing that the company or the supplier changes afterwards takes the bill away:** not a cancel, not an approver who leaves, not a supplier who moves. The seller still waits when the company pauses all payments, when somebody else who got a part closes the wallet to the token, or when the approval ends before the bill is paid. After that end the company must approve the invoice again. Until the seller has its money, the buyer still owes it.
* **Without a contract of your own:** the supplier's page in BankFile has the button "Pay my own supplier with this bill". It also has "Get paid now", where the company pays the bill before its day for what the supplier offers: `offer` and `pay_early` in [INTERFACE.md](../INTERFACE.md).

On the test network, on 30 December 2026, [a supplier paid 25 with an approved bill of 40](https://stellar.expert/explorer/testnet/tx/c0e8388767ef2738677f814ae4eaab16504c27b0ebb665e60dd2de4c4eb80ea8). Refused were [25 once more](https://stellar.expert/explorer/testnet/tx/8c68507784ccb5eb112152e3a4ef0ac0c5ee34c027425a228365aaa9edb015e7), [16 at another seller](https://stellar.expert/explorer/testnet/tx/c68508b8549cc8fd6b7e70414ffa8a6de8ee215b90ea67b3d38a3716bb161dc1), where 15 was left, and [a bill that somebody made up](https://stellar.expert/explorer/testnet/tx/093003336458e697d311074413f95813377b2e717f4589c96948483001cb5a18). It paid the other seller [10](https://stellar.expert/explorer/testnet/tx/e3d012d20ad9fb48470aa60081aa85f3a0364eecfec21fef4cc10fc0da1de2e0). Then [the company paid the bill](https://stellar.expert/explorer/testnet/tx/8c7c7a5a5369e29800365eb135ee0e79bbf5885a60793fdb0b17be2b28e17520): 25 and 10 to the two sellers, and 5 to the supplier. [The paid bill](https://stellar.expert/explorer/testnet/tx/42e10767c094ee5332724f3bf6d8f47785a8cb2556fea300b5775441ba03ee0d) was refused too. To play it again: [`tests/pass_on_testnet.py`](tests/pass_on_testnet.py).

[`tests/pay_once.rs`](tests/pay_once.rs) is this example with everything around it: set up the contract, let a supplier in, approve twice, pay an order with the bill, see that more than what is left is refused, pay another seller with the rest, pay the bill, and see that everybody got the right money and that a second payment is refused. Run it with `cargo test`.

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
