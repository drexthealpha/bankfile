# bankfile-client

Use the payout contract from your own Soroban contract, or run the real one in your tests. The contract holds a company's tokens and pays an approved list; each invoice or grant has a key, and **a key is paid once**. More than a set amount needs two people.

Not on crates.io yet. Testnet only: no outside security expert has checked it.

```toml
[dependencies]
bankfile-client = { git = "https://github.com/drexthealpha/bankfile", tag = "v0.1.0" }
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
* **Nothing that the company or the supplier changes afterwards takes the seller's part away:** not a cancel, not the end of the approval, not an approver who leaves, not a supplier who moves.
* **The money is set aside at once.** If the company's contract does not hold it, `assign` is refused. So a seller that uses `assign`, as here, never delivers for money that is not there. With `assign_waiting` the part waits until the company has the money, and anybody may then call `lock`. The view `set_aside` says in `locked` which of the two it is. The same when two approvers have not allowed so much to be set aside for this supplier (`allow_set_aside`). After that the company cannot use it for another bill or take it out. The view `set_aside` shows the parts, and the bill itself says from which day it is paid (`due`).
* **The seller can pay on with its part.** `pass_on` gives some or all of it to somebody else, at full value, signed by the seller's wallet alone. That one can do the same.
* **What can still make the seller wait:** a pause of all payments, until 7 days after the bill's day at most, or a wallet of its own that is closed to the token. From the bill's day on anybody can call `pay_part`, which pays one part alone, also when the company has no money for the rest of the bill. Until the seller has its money, the buyer still owes it.
* **Without a contract of your own:** the supplier's page in BankFile has the button "Pay my own supplier with this bill". The contract also has `offer` and `pay_early`, for a bill that is paid before its day for less. No page of BankFile calls them.

On the test network, on 30 December 2026, [a supplier paid 25 with an approved bill of 40](https://stellar.expert/explorer/testnet/tx/7953d7a10e60b03fc1dc329f323aa52312abcba8b72298ada94bf3fce2003f3e). Refused were [25 once more](https://stellar.expert/explorer/testnet/tx/3f73c1496b74c85ddbd5dd0094fca06bc7b592c3cc5f5a9a057f0b0268744118), [16 at another seller](https://stellar.expert/explorer/testnet/tx/58e7de513f4f1e0d8cd229f71ad6752b252215f4f3a91d97d7acce0077afb2af), where 15 was left, and [a bill that somebody made up](https://stellar.expert/explorer/testnet/tx/a8746e49b270587a48cb34737223ffed5a3296b2757e65a27f8eda862948f1ef). It paid the other seller [10](https://stellar.expert/explorer/testnet/tx/8c19db2ead7924902f84f5f97728d2aa8382dc6a79845f46cf647e9a01c8e956). The first seller paid [15 of its 25 to a third company](https://stellar.expert/explorer/testnet/tx/e67d1c97b72a7a3390dfbf04bc9920d1fd73022287d24407ec89761cafb68a07), which got them [alone](https://stellar.expert/explorer/testnet/tx/73b41a4b4033f8afb0040fd43eb25b9a8da2670308f3ecec803d87d4e8479260). Then [the company paid the bill](https://stellar.expert/explorer/testnet/tx/49d92ae6681f491e9e1d1a2ff22ac916b7a145b583c069cb0014f061015c7f1e): 10 and 10 to the two sellers, and 5 to the supplier. [The paid bill](https://stellar.expert/explorer/testnet/tx/2af917ec1d97117805ab605c271b7212a8121b9580e525354fe967de012b29b0) was refused too. To play it again: [`tests/pass_on_testnet.py`](tests/pass_on_testnet.py).

[`tests/pay_once.rs`](tests/pay_once.rs) is this example with everything around it: set up the contract, let a supplier in, approve twice, pay an order with the bill, see that more than what is left is refused, pay another seller with the rest, pay a third company with a part of a part, pay the bill, and see that everybody got the right money and that a second payment is refused. Run it with `cargo test`.

## Through several companies, in one transaction

Ore Ltd gets a part of your bill, and pays its own suppliers from a payout contract of its own. [`contract/relay`](../relay/src/lib.rs) is a small contract that connects the two. On the bill's day BankFile's server calls `pay_all`: your contract pays the whole bill, with Ore's part, and Ore's contract pays its own bills from it. [Done on the test network by two companies, each with its own server](https://stellar.expert/explorer/testnet/tx/26be17496d6bb6239e1b1251a015d79eb3d8e897b4ec00db1ba9886d7919c4ec).

```rust
pub fn pay_all(env: Env, bills: Vec<Bills>) {
    for next in bills.iter() {
        Client::new(&env, &next.company).pay(&next.batch, &next.lines);
    }
}
```

With a BankFile of its own, Ore opens the file with its approved bill, pastes the link that Steel sent it, and presses one button. Without one, its program says which of its bills follow, at `POST /api/part/<key>/next`. Your server takes them only from a contract that has a part of the bill, this code and this coin, and it never signs for what another contract asks. If Ore's contract refuses, your bill is paid alone, as always.

If you have no server, or only the part is to be paid, anybody calls `run`:

```rust
pub fn run(env: Env, payer: Address, keys: Vec<BytesN<32>>, then: Vec<Bills>) {
    let first = then.first_unchecked();
    Client::new(&env, &payer).pay_part(&keys, &first.company);
    for next in then.iter() {
        Client::new(&env, &next.company).pay(&next.batch, &next.lines);
    }
}
```

Your contract pays Ore's contract, and Ore's contract pays the bills that Ore's own approvers approved. If one contract refuses, nothing moves in any of them. The relay holds no money, keeps nothing and has no owner, so it needs no trust.

On the test network, on 31 December 2026: Steel Ltd gave Ore 5 of your bill of 8, and [it waited](https://stellar.expert/explorer/testnet/tx/83f0dafc16f4caed9002762b7cf38011920e838710d4842027e7c560152dd4b6). [Your customer paid](https://stellar.expert/explorer/testnet/tx/9c2d5fec62ed518a53f775c8bbe65663ed63fecf8ecd6db2c44b644d28ad5c97), and [one call locked the money](https://stellar.expert/explorer/testnet/tx/2d4d743739ee6bf26e35440318191896c75887195927f252e2d2dd772f66f054). On the bill's day somebody with no rights in either company [carried it through both](https://stellar.expert/explorer/testnet/tx/5576fcaa0e3d038d58b20f569afb671f50f109138f5a1a3b67684b76169f20ff): 5 from your contract to Ore's, and 3 from Ore's to Mine Co.

When a bill is due as soon as the customer pays, nobody has to lock or wait. The customer signs `collect`:

```rust
pub fn collect(
    env: Env,
    customer: Address,
    token: Address,
    invoice: MuxedAddress,
    amount: i128,
    bills: Vec<Bills>,
) {
    customer.require_auth();
    TokenClient::new(&env, &token).transfer(&customer, &invoice, &amount);
    Self::pay_all(env, bills);
}
```

If one company refuses, the customer keeps its money, and can pay the invoice alone. On 1 January 2027 [one payment of a customer](https://stellar.expert/explorer/testnet/tx/ca722f8e9b77a985648b51641507d11f2572190dda2cabc672dec69069813399) of 1000 left 200 with the first company and paid five others through three contracts. When only the first company has a contract, one list is enough: [`online/minute.js`](../../online/minute.js) does that from a plain web page, without a server.

* **The lock is a promise to Ore, not to Ore's supplier.** That one is sure of its money only when Ore's own contract has locked its part too.
* **Anybody may also send Ore's part alone**, with `pay_part`. It is then Ore's free money, and Ore pays its suppliers with a payment of its own.
* **`locked` asks the contract that you name.** A false contract can answer anything, so compare its code with the fingerprint in [INTERFACE.md](../INTERFACE.md) first.

[`tests/two_companies.rs`](tests/two_companies.rs) runs both ends: the money that arrives, and a refusal that moves nothing. Run it with `cargo test`. On the test network: [`tests/two_companies_on_testnet.py`](tests/two_companies_on_testnet.py).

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
