# Contract interface

One contract instance serves one company. It holds the company's tokens and pays only what the company's people approved.
Times are unix seconds. Amounts are whole token units (7 decimals for a Stellar asset: 1250.00 = 12500000000).

## Functions

```rust
__constructor(approvers: Vec<Address>, token: Address, limit: i128, change_wait: u64, window: u64)

// Payees
link_payee(payee_hash: BytesN<32>, address: Address, approver: Address)     // signed by address AND approver
request_change(payee_hash: BytesN<32>, new: Address, by: Address)           // `by`: old address, or an approver (two needed)
apply_change(payee_hash: BytesN<32>)                                        // anyone, after the wait
cancel_change(payee_hash: BytesN<32>, by: Address)                          // old address or one approver

// Approvers. At least one of remove and add must be given; both together replace one person.
request_approver_change(remove: Option<Address>, add: Option<Address>, by: Address)   // two approvers, one call each
apply_approver_change(remove: Option<Address>, add: Option<Address>)        // anyone, after the wait; signed by `add` if given
cancel_approver_change(remove: Option<Address>, add: Option<Address>, by: Address)    // one approver, but not `remove`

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
change(payee_hash: BytesN<32>) -> Option<Change>
repeat(key: BytesN<32>) -> Option<Repeat>                                   // unused repeat approval
linked_by(payee_hash: BytesN<32>) -> Option<Address>                        // whose approval alone does not pay this supplier
approver_change(remove: Option<Address>, add: Option<Address>) -> Option<ApproverChange>
left_for_one() -> i128                                                      // largest batch one person may approve alone now
config() -> Config
line_hash(line: Line) -> BytesN<32>                                         // the hash the contract expects

struct Line   { keys: Vec<BytesN<32>>, seq: u32, payee_hash: BytesN<32>, amount: i128, proof: Vec<BytesN<32>> }   // 1 to 20 keys
struct Paid   { total: i128, count: u32, last_seq: u32, joined: u32 }       // joined: invoices in the first payment
struct Batch  { total: i128, count: u32, expires: u64, first: Address, second: Option<Address>, needs_two: bool,
                paid_total: i128, paid_count: u32, cancelled: bool }
struct Change { new: Address, by: Address, second: Option<Address>, ready_at: Option<u64> }     // None: waits for a second approver
struct ApproverChange { by: Address, second: Option<Address>, ready_at: Option<u64> }           // the same
struct Repeat { seq: u32, amount: i128, payee_hash: BytesN<32>, approver: Address }
struct Config { approvers: Vec<Address>, token: Address, limit: i128, change_wait: u64, window: u64, paused: bool }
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
`||` joins bytes. In Python: `scval.to_address(a).to_xdr_bytes()`. Working code: `testnet/bankfile_client.py`. **From your own contract or script:** [client/README.md](client/README.md), ten lines each.

The payee's address is inside the leaf. If the address changes after approval the line fails; make a new batch.

## Lines that pay several invoices

* `keys` holds one key per invoice, in a fixed order. The approval covers the whole list and its order.
* The line is paid only if every key is unused. If one was used, the whole line fails (`AlreadyPaid`): hold it. Otherwise all keys are marked paid in the same step.
* **The server must split a joined reference** such as `G-1 - G-2` into its invoices and make a key for each. The contract sees only hashes, so it cannot notice a joined reference sent as one key. If the server cannot split it with certainty, hold the line.
* The contract does not know how much of the sum belongs to which invoice. `paid(key).total` counts the full amount of every payment that named the key. When `joined` is above 1 that sum is shared: do not add totals over keys.
* A line with `seq` above 1 must have exactly one key.
* The same key in two lines of a batch: the second line is refused, unless a second person approved it with `approve_repeat`.

## Who may approve, and how much

* **One person alone** may approve batches up to `limit` within any `window` seconds. All batches approved by one person count together, whoever approved them. Counting each person or each supplier alone would let two people split a payment, or one person split it over two suppliers' batches.
* The first approval decides. A batch that fits into what is left is counted, and one person is enough. A batch that does not fit needs two people, and is not counted. The decision stays until the batch expires or is cancelled.
* The time that counts is the approval, not the payment. An approval can be paid until it expires, so approvals of several windows can be paid on one day.
* What was counted stays counted for the whole window, also if the batch is cancelled or a second person approves it too.
* With `limit = 0` every batch needs two people. After 100 batches approved alone within a window, further ones need two.
* **It is a limit per window, not per supplier.** One person can still pay `limit` in every window. Choose the limit as what the company can afford to lose in that time.
* **Approvals count only while the signer is an approver**, checked at each `pay`. This holds for batches, `approve_repeat`, requested changes and votes to resume. If only one of two approvals is left, another approver calls `approve` with the same numbers. If none is left, the batch starts again and is counted again.
* **A supplier's linker is not enough.** A line needs an approval by a present approver other than the one who linked its supplier. Otherwise one person could link an own wallet and pay it. Two approvals always satisfy this. It holds after the supplier moves to a new address too. Once two approvers chose the address together, `linked_by` is empty and the rule no longer applies.
* The contract knows keys, not people. An approver who was given a new key counts as another person, so review the suppliers they linked.
* **Changing the approvers:** two approvers make the same request, `change_wait` passes, then anyone applies it. A new approver must sign that step, which shows that the address works. There are never fewer than two approvers.
* A removed address can never be an approver again, so its old approvals cannot come back to life. That person needs a new key.
* These three calls also work while paused, and the person to be removed cannot cancel. So a stolen key cannot prevent its own removal. **This needs three or more approvers:** of two, neither can remove the other alone.
* Suppliers that a removed person linked stay linked. Check them.

### Who may call what

Tried on testnet as a stranger, the server, one approver and a removed approver: `testnet/who_may_call.py`, 90 of 90 as below.

| Function | Stranger, server or removed approver | One approver alone |
|---|---|---|
| `link_payee` | refused | refused without the supplier's signature |
| `request_change`, `request_approver_change` | refused (the supplier's old address may use the first) | first of two, no wait starts |
| `apply_change`, `apply_approver_change` | works once two approvers (or the supplier) asked and the wait is over | the same |
| `cancel_change`, `cancel_approver_change`, `cancel`, `pause` | refused (the supplier's old address may use the first) | works; not against one's own removal |
| `approve` | refused | enough only within what is left of the limit |
| `approve_repeat` | refused | only for a batch whose first approver is someone else |
| `pay` | works for lines that are approved, and pays only the linked supplier | the same; own approval alone does not pay a supplier they linked |
| `resume` | refused | first of two, still paused |
| views | the same answer for everybody | the same |
| `__constructor` | refused after set-up | refused after set-up |

The server cannot use an approver's signature for another batch, or a second time.

## Rules the server must know

* First payment on every key of a line: `seq = 1`. Later ones: `seq = paid(key).last_seq + 1`, after `approve_repeat` for that exact key, seq, amount and payee, by someone other than the batch's `first` approver. A new `approve_repeat` replaces the old one.
* `approve` is one call per person. The second call must repeat the same total, count and expires.
* `expires` must be in the future and at most 30 days ahead. `pay` works while `now < expires`.
* An expired or cancelled root can be approved again; approvals start from zero, lines already paid stay paid.
* A batch may be paid in several `pay` calls. The sum and number of lines can never pass the approved total and count, and must match them when the last line is paid.
* While paused only `resume`, `cancel`, `cancel_change`, `pause`, the three calls that change approvers, and views work.
* One bad line refuses the whole `pay` call. Simulate first, drop or hold the bad line, send the rest. A payee with no trustline for the token fails inside the token contract, with that contract's error.
* **After a crash:** a key counts as paid at `seq` when `paid(key).last_seq >= seq`. Never decide from the server's own records. If every key of a line is paid, do not send the line. If only some are, another line paid them: hold it. Sending a paid line again is refused.
* **A resource fee can pass 429 lumens**, the most a plain transaction can carry. Such a transaction must be sent inside a fee bump; `Testnet.send` in `testnet/bankfile_client.py` shows how.
* **Signing for a second person** (the approver in `link_payee`): testnet simulation returns credentials of type `ADDRESS_V2`. Read them from `credentials.address_v2`, not only `credentials.address`, or the entry goes out unsigned and fails with `Error(Auth, InvalidAction)`.
* **Ask `paid`, never read the ledger entry yourself.** An archived record can look missing to a program that reads entries directly. The contract and its views always see it.
* Unspent money leaves only as a payment. To take it back, link the company's own address as a payee and pay it.

## Errors (`Error(Contract, #n)`)

| n | Name | Meaning |
|---|---|---|
| 1 | BadSetup | fewer than 2 approvers, a duplicate, negative limit, no wait or no window |
| 2 | NotApprover | signer is not allowed to do this, or someone who asked for this change was removed |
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
| 13 | BadAddress | new address is the current one or this contract; or it is or was an approver; or no address was given |
| 14 | BatchNotFound | |
| 15 | BatchExpired | |
| 16 | BatchCancelled | |
| 17 | BadExpiry | in the past or more than 30 days ahead |
| 18 | BatchMismatch | second approval names other numbers, or the last line does not complete the total |
| 19 | SecondApprovalNeeded | too few approvals by people who are approvers now |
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
| 30 | TooFewApprovers | fewer than two approvers would be left |
| 31 | OnlyLinkerApproved | the line's supplier was linked by the only present approver of the batch; another approver must approve too |

## Events

First topic is the name; `*` marks further topics; the rest is a map. A field without a value (`ready_at`, `remove` or `add`) is left out of the map.

`payment(payee_hash*, keys, seq, amount)`, `batch_approved(batch_root*, approver, total, count, expires, ready)`,
`batch_cancelled(batch_root*, approver)`, `repeat_approved(key*, seq, amount, payee_hash, approver)`,
`payee_linked(payee_hash*, address, approver)`, `change_requested(payee_hash*, new, by, ready_at)`,
`change_applied(payee_hash*, address)`, `change_cancelled(payee_hash*, by)`,
`approver_change_requested(remove, add, by, ready_at)`, `approver_change_applied(remove, add)`, `approver_change_cancelled(remove, add, by)`, `pause_changed(paused, approver)`.

A refused call changes nothing, so it leaves no event: the error code is the record. RPC servers keep events for a limited time; use `paid` for the truth.

## Why it is made this way

* `request_change` names who asks, because the supplier's old address may ask alone and an approver may not.
* A waiting change can be cancelled. The wait protects nobody unless someone can stop a wrong change.
* Keys are made with a secret (HMAC), not with a plain hash. Invoice numbers are easy to guess, so anyone could test a plain hash.

## Deployed test copy

| | |
|---|---|
| Network | Stellar testnet |
| Contract | `CDEGKSVK43WULYFD4BTT6HB5INHSK7WNGFWV6X2LFZECD36FYU5UXHTQ` |
| Token | Circle's test USDC, `CBIELTK6YBZJU5UP2WWQEUCYKLPU6AUNZ2BQ4WWFEIE3USCIHMXQDAMA` |
| Code | `wasm/bankfile.wasm`, 38,726 bytes, SHA-256 `1ef6434d935298654b2a414805d392ad87c93e721bbe705d0d2d7cf37e2cdade` |

Its approvers were throwaway keys that no longer exist. Deploy your own copy to use it.

## Rent

Nearly all of a payment's cost is rent for the new paid record. The contract pays for the shortest life the network allows and renews nothing.

* An entry that nobody uses for 7 days on testnet (120 on mainnet) is archived. The call that needs it later restores it and pays about as much as for a new record. Simulating before sending does this by itself.
* **An archived record cannot look unpaid.** The network runs no call on it before it is restored.

**What is shown:** a unit test lets every record be archived and then tries to pay again: refused (`rule8_an_archived_paid_record...`). On testnet it cannot be shown before 30 December 2026, because 7 days is the shortest life. A paid record was left there for it; from that day until 19 January 2027 run `python testnet/archived_record.py check testnet/archived_record.json`.

## Limits and costs, measured on testnet on 22 December 2026

| Invoices per line | Most lines in one transaction | What stops it | Cost of that transaction |
|---|---|---|---|
| 1 | 33 | event size, 16,384 bytes | 91 lumens |
| 2 | 31 | event size | 172 lumens |
| 20 | 9 | 200 written entries | 498 lumens |

Each line went to a different supplier with a normal account. Use at most 25 lines per call, and fewer when lines carry many invoices: a call that must also restore archived suppliers writes more entries.

**These prices change by the hour.** Above 7 GB of stored data the network raises rent steeply, and testnet passed that on this day: uploading almost the same code cost 758 lumens at 10:15 UTC and 2,667 at 11:38. Uploading code that is already there is nearly free.

* 25 lines: 31.5 lumens at about 10:43 UTC, 69 about two hours later.
* Creating a contract from uploaded code and linking a supplier cost one to a few lumens each. The table above is from the later run.
* On mainnet the same upload was estimated at 52 lumens on this day. Payments there were not measured.

## Build and test

```
cargo test                                   # 79 tests
./build.sh                                   # writes wasm/, needs stellar-cli 30.0.1
pip install -r testnet/requirements.txt
python testnet/run_testnet.py result.json    # every rule, about 20 minutes, makes its own keys
python testnet/who_may_call.py result.json   # every function as four callers, about 10 minutes
```

Built against Protocol 30: soroban-sdk 30.0.0 and stellar-cli 30.0.1.
