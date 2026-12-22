# bankfile-client

Use the payout contract from your own Soroban contract, or run the real one in your tests. The contract holds a company's tokens and pays an approved list; each invoice, salary or grant has a key, and **a key is paid once**. More than a set amount needs two people.

Not on crates.io yet. Testnet only: no outside security expert has checked it.

```toml
[dependencies]
bankfile-client = { path = "contract/client" }     # or git = "..." once this repository is public
```

## Ten lines

A contract that asks whether a grant was paid, and does something only then:

```rust
#[contract]
pub struct Badge;

#[contractimpl]
impl Badge {
    /// True once the payout contract has paid this grant.
    pub fn earned(env: Env, payouts: Address, grant: BytesN<32>) -> bool {
        Client::new(&env, &payouts).paid(&grant).count > 0
    }
}
```

[`tests/pay_once.rs`](tests/pay_once.rs) is this example with everything around it: set up the contract, link a payee, approve twice, pay, and see the second payment refused. Run it with `cargo test`.

## What is in it

* `Client`, and every type and `Error` of the contract.
* Calls return soroban-sdk's own `Error`, so compare with `Error::AlreadyPaid.into()`.
* Your contract does not carry the payout contract inside it: this example builds to 832 bytes.
* `WASM`, the built contract, for `env.register(WASM, (...))` in tests. The crate does not compile when the file is not the one whose SHA-256 is written in `src/lib.rs`.

It is made for soroban-sdk 25 (tested with 25.3.0). Use version 25 in your own `Cargo.toml` too: with another one the two `Env` types do not match. For soroban-sdk 30, change the version in this crate's `Cargo.toml`: it compiles with 30.1.0, but we did not run it, and version 30 needs the Stellar command line tool for the wasm build.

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
p.link("grantee 1", grantee, carla)                                  # the grantee signs too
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
