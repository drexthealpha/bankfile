# Contract interface

One contract instance serves one company. It holds the company's tokens and pays only what the company's people approved.
Times are unix seconds. Amounts are whole token units (7 decimals for a Stellar asset: 1250.00 = 12500000000).

## Functions

Names marked `+` were added to the agreed list; the reason is in "Differences from the agreed list".

```rust
__constructor(approvers: Vec<Address>, token: Address, limit: i128, change_wait: u64)

// Payees
link_payee(payee_hash: BytesN<32>, address: Address, approver: Address)     // signed by address AND approver
request_change(payee_hash: BytesN<32>, new: Address, by: Address)           // + `by`: old address, or an approver (two needed)
apply_change(payee_hash: BytesN<32>)                                        // anyone, after the wait
cancel_change(payee_hash: BytesN<32>, by: Address)                          // + old address or one approver

// Batches
approve(batch_root: BytesN<32>, total: i128, count: u32, expires: u64, approver: Address)
approve_repeat(key: BytesN<32>, seq: u32, amount: i128, payee_hash: BytesN<32>, approver: Address)
pay(batch_root: BytesN<32>, lines: Vec<Line>)                               // anyone; all lines are paid or none
cancel(batch_root: BytesN<32>, approver: Address)

// Emergency stop
pause(approver: Address)
resume(approver: Address) -> bool                                           // true once a second approver has agreed

// Views (simulate, no signature)
paid(key: BytesN<32>) -> Paid                                               // all zero when never paid
payee(payee_hash: BytesN<32>) -> Option<Address>
batch(batch_root: BytesN<32>) -> Option<Batch>
change(payee_hash: BytesN<32>) -> Option<Change>                            // +
repeat(key: BytesN<32>) -> Option<Repeat>                                   // + unused repeat approval
config() -> Config                                                          // +
line_hash(line: Line) -> BytesN<32>                                         // + the hash the contract expects

struct Line   { keys: Vec<BytesN<32>>, seq: u32, payee_hash: BytesN<32>, amount: i128, proof: Vec<BytesN<32>> }   // 1 to 20 keys
struct Paid   { total: i128, count: u32, last_seq: u32, joined: u32 }       // joined: invoices in the first payment
struct Batch  { total: i128, count: u32, expires: u64, first: Address, second: Option<Address>,
                paid_total: i128, paid_count: u32, cancelled: bool }
struct Change { new: Address, by: Address, ready_at: Option<u64> }          // None: waits for a second approver
struct Repeat { seq: u32, amount: i128, payee_hash: BytesN<32>, approver: Address }
struct Config { approvers: Vec<Address>, token: Address, limit: i128, change_wait: u64, paused: bool }
```

## Hashes the server makes (off chain)

`LP(x)` = 4-byte big-endian length, then the UTF-8 bytes. `salt` = 32 random bytes per company.

```
payee_hash = HMAC-SHA256(salt, LP("payee") || LP(company) || LP(supplier id))
key        = HMAC-SHA256(salt, LP("key") || LP(company) || LP(supplier id) || LP(invoice))
```

* `invoice` is uppercased, then reduced to A-Z and 0-9. **If nothing is left, hold the line.** As a second guard send 32 zero bytes as the key: the contract refuses it (`NoReference`). The contract cannot see whether a real key came from an empty reference.
* **The salt must never change and must be backed up.** With another salt an old invoice looks new and can be paid again.
* The contract treats both values as opaque.

## Batch root

```
leaf = SHA256(0x00 || number of keys (u32, 4 bytes BE) || every key in order || seq (u32, 4 bytes BE) || payee_hash || amount (i128, 16 bytes BE)
              || XDR(ScVal address of the payee) || XDR(ScVal address of the token))
node = SHA256(0x01 || smaller child || larger child)      // children compared as bytes
```

Pair neighbours left to right; an odd last node moves up unchanged. One line: root = leaf, proof = [].
`proof` lists sibling hashes from the leaf up; levels where the node moved up add nothing.
`||` joins bytes. In Python: `scval.to_address(a).to_xdr_bytes()`. Working code: `testnet/bankfile_client.py`.

The payee's address is inside the leaf. If the address changes after approval the line fails; make a new batch.

## Lines that pay several invoices

* `keys` holds one key per invoice, in a fixed order. The approval covers the whole list and its order.
* The line is paid only if every key is unused. If one was used, the whole line fails (`AlreadyPaid`): hold it. Otherwise all keys are marked paid in the same step.
* **The server must split a joined reference** such as `G-1 - G-2` into its invoices and make a key for each. The contract sees only hashes, so it cannot notice a joined reference sent as one key. If the server cannot split it with certainty, hold the line.
* The contract does not know how much of the sum belongs to which invoice. `paid(key).total` counts the full amount of every payment that named the key. When `joined` is above 1 that sum is shared: do not add totals over keys.
* A line with `seq` above 1 must have exactly one key.
* The same key in two lines of a batch: the second line is refused, unless a second person approved it with `approve_repeat`.

## Rules the server must know

* First payment on every key of a line: `seq = 1`. Later ones: `seq = paid(key).last_seq + 1`, after `approve_repeat` for that exact key, seq, amount and payee, by someone other than the batch's `first` approver. A new `approve_repeat` replaces the old one.
* `approve` is one call per person. The second call must repeat the same total, count and expires. A second approver is needed when `total > limit`.
* `expires` must be in the future and at most 30 days ahead. `pay` works while `now < expires`.
* An expired or cancelled root can be approved again; approvals start from zero, lines already paid stay paid.
* A batch may be paid in several `pay` calls. The sum and number of lines can never pass the approved total and count, and must match them when the last line is paid.
* While paused only `resume`, `cancel`, `cancel_change`, `pause` and views work.
* One bad line refuses the whole `pay` call. Simulate first, drop or hold the bad line, send the rest. A payee with no trustline for the token fails inside the token contract, with that contract's error.
* **After a crash:** a key counts as paid at `seq` when `paid(key).last_seq >= seq`. Never decide from the server's own records. If every key of a line is paid, do not send the line. If only some are, another line paid them: hold it. Sending a paid line again is refused.
* **Signing for a second person** (the approver in `link_payee`): testnet simulation now returns credentials of type `ADDRESS_V2`. Read them from `credentials.address_v2`, not only `credentials.address`, or the entry goes out unsigned and fails with `Error(Auth, InvalidAction)`.
* `paid` records may be archived after about 6 months without use. They are not lost: simulation adds the restore step and the old value comes back. Always simulate before sending.
* Unspent money leaves only as a payment. To take it back, link the company's own address as a payee and pay it.

## Errors (`Error(Contract, #n)`)

| n | Name | Meaning |
|---|---|---|
| 1 | BadSetup | fewer than 2 approvers, a duplicate, negative limit, or no wait |
| 2 | NotApprover | signer is not allowed to do this |
| 3 | Paused | |
| 4 | BadAmount | zero or negative amount, total or count |
| 5 | Overflow | |
| 6 | NoReference | no keys, or a key of 32 zero bytes |
| 7 | AlreadyLinked | use request_change |
| 8 | NotLinked | payee has no address |
| 9 | SamePerson | a different person must sign |
| 10 | NoChange | no change is waiting |
| 11 | ChangePending | another change is waiting; cancel it first |
| 12 | TooEarly | the wait is not over, or the second approver is missing |
| 13 | BadAddress | new address is the current one or this contract |
| 14 | BatchNotFound | |
| 15 | BatchExpired | |
| 16 | BatchCancelled | |
| 17 | BadExpiry | in the past or more than 30 days ahead |
| 18 | BatchMismatch | second approval names other numbers, or the last line does not complete the total |
| 19 | SecondApprovalNeeded | total is above the limit |
| 20 | LineNotInBatch | keys, their order, seq, payee, address, token or amount differs from what was approved |
| 21 | AlreadyPaid | at least one key of the line was already paid at this seq |
| 22 | RepeatNotApproved | no matching repeat approval by a second person |
| 23 | BadSequence | seq is not the next one, or is above 1 on a line with several keys |
| 24 | OverBatchTotal | more money or lines than approved |
| 25 | NoLines | |
| 26 | NotPaused | |
| 27 | AlreadyApproved | two people have already approved |
| 28 | TooManyKeys | more than 20 keys in a line |
| 29 | RepeatedKey | the same key twice in one line |

## Events

First topic is the name; `*` marks further topics; the rest is a map.

`payment(payee_hash*, keys, seq, amount)`, `batch_approved(batch_root*, approver, total, count, expires, ready)`,
`batch_cancelled(batch_root*, approver)`, `repeat_approved(key*, seq, amount, payee_hash, approver)`,
`payee_linked(payee_hash*, address, approver)`, `change_requested(payee_hash*, new, by, ready_at)`,
`change_applied(payee_hash*, address)`, `change_cancelled(payee_hash*, by)`, `pause_changed(paused, approver)`.

A refused call changes nothing, so it leaves no event: the error code is the record. RPC servers keep events for a limited time; use `paid` for the truth.

## Differences from the agreed list

* `request_change` has `by`: rule 5 says who may ask, so the contract must know who signed.
* `cancel_change` is new: the wait protects nobody unless someone can stop a wrong change.
* `change`, `repeat`, `config`, `line_hash` are read-only helpers.
* `Line.keys` replaces `Line.key` (agreed 22 Dec), and `Paid.joined` is new.
* Keys use HMAC with the salt instead of plain SHA-256, to meet rule 1 and rule 6 together.

## Deployed test copy

| | |
|---|---|
| Network | Stellar testnet |
| Contract | `CBVT2UUGNLBTEYCLDJZK72HP3XPZYS57R2CB56YUVRXIZ2J2FB7ABRZR` |
| Token | Circle's test USDC, `CBIELTK6YBZJU5UP2WWQEUCYKLPU6AUNZ2BQ4WWFEIE3USCIHMXQDAMA` |
| Code | `wasm/bankfile.wasm`, 28,980 bytes, SHA-256 `3a1d53bfa5fce38b262738daf4c06f8a4db59b9eb0a501a36c2d8cf5cc669c9b` |

Its approvers were throwaway keys that no longer exist. Deploy your own copy to use it.

## Limits and costs, measured on testnet on 22 December 2026

| Invoices per line | Most lines in one transaction | What stops it | Cost of that transaction |
|---|---|---|---|
| 1 | 33 | event size, 16,384 bytes | 19.8 lumens |
| 2 | 31 | event size | 37.2 lumens |
| 20 | 9 | 200 written entries | 108 lumens |

Each line went to a different supplier with a normal account. Use at most 25 lines per call, and fewer when lines carry many invoices.

* First deploy: 88.6 lumens (upload 20.6, create 68.0). Most of it is 30 days of rent for the code. It is far less if the same code is already on the network.
* One line: 0.60 lumens. 25 lines: 15.0. Nearly all of it is about 6 months of rent for each paid record.
* The first call after a day or more also renews the code's 30 days, and pays for the days that passed.
* Linking a supplier: 0.42 lumens. Testnet rent changes; mainnet cost is unknown.

## Build and test

```
cargo test                                   # 56 tests
./build.sh                                   # writes wasm/, needs Node.js for wasm-opt
pip install -r testnet/requirements.txt
python testnet/run_testnet.py result.json    # about 15 minutes, makes its own keys
```

SDK 25.3.0 is used because it builds with plain cargo. SDK 30 needs the Stellar command line tool.
