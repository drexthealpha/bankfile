# Contract interface

One contract instance serves one company. It holds the company's tokens and pays only what the company's people approved.
Times are unix seconds. Amounts are whole token units (7 decimals for a Stellar asset: 1250.00 = 12500000000).

## Functions

```rust
__constructor(people: Vec<Person>, token: Address, limit: i128, change_wait: u64, window: u64)

// Payees
vouch(payee_hash: BytesN<32>, code: BytesN<32>, by: Address)                // one of the people, who ordered from the supplier
link_payee(payee_hash: BytesN<32>, address: Address, signature: BytesN<64>) // signed by address; `signature` is made with the code
request_change(payee_hash: BytesN<32>, new: Address)                        // signed by the supplier's present address
apply_change(payee_hash: BytesN<32>)                                        // anyone, after the wait
cancel_change(payee_hash: BytesN<32>, by: Address)                          // present address or one approver

// People. At least one of remove and add must be given; both together replace one person.
request_approver_change(remove: Option<Address>, add: Option<Person>, by: Address)    // two approvers, one call each
apply_approver_change(remove: Option<Address>, add: Option<Person>)         // anyone, after the wait; signed by `add` if given
cancel_approver_change(remove: Option<Address>, add: Option<Person>, by: Address)     // one approver, but not `remove`

// Batches
approve(batch_root: BytesN<32>, total: i128, count: u32, expires: u64, approver: Address, lines: Vec<Line>)
                                                                            // `lines`: paid at once, or an empty list
approve_repeat(key: BytesN<32>, seq: u32, amount: i128, payee_hash: BytesN<32>, approver: Address)
pay(batch_root: BytesN<32>, lines: Vec<Line>)                               // anyone; all lines are paid or none
cancel(batch_root: BytesN<32>, approver: Address)
assign(batch_root: BytesN<32>, line: Line, to: Address, amount: i128) -> Address          // signed by the supplier; sets money aside for `to`. Returns the supplier
assign_waiting(batch_root: BytesN<32>, line: Line, to: Address, amount: i128) -> Address  // the same, but without enough money all parts of the bill wait
lock(batch_root: BytesN<32>, line: Line)                                    // anyone: sets the money aside for the parts that wait, once it is there
pass_on(keys: Vec<BytesN<32>>, from: Address, to: Address, amount: i128)    // signed by `from`, who has a part of the bill and pays `to` with it. `keys`: all of the bill
pay_part(keys: Vec<BytesN<32>>, to: Address)                                // anyone, from the bill's day on: pays the part of `to` alone
allow_set_aside(payee_hash: BytesN<32>, most: i128, approver: Address) -> bool   // the most that may be set aside for this supplier's bills, 0 at first; two approvers to raise it, one to lower it
offer(batch_root: BytesN<32>, line: Line, amount: i128)                     // signed by the supplier: it takes this much if the bill is paid now
pay_early(batch_root: BytesN<32>, line: Line, amount: i128, approver: Address)              // one approver pays what was offered, before the day

// Emergency stop
pause(approver: Address)
resume(approver: Address) -> bool                                           // true once a second approver has agreed

// Views (simulate, no signature)
paid(key: BytesN<32>) -> Paid                                               // all zero when never paid
payee(payee_hash: BytesN<32>) -> Option<Address>
will_pay(batch_root: BytesN<32>, line: Line) -> Option<Address>             // where, while the line is approved, unpaid and no part is passed on; else nothing
set_aside(key: BytesN<32>) -> Option<PassedOn>                              // the parts of a bill: how much is paid, and who gets what is unpaid
aside_of(payee_hash: BytesN<32>) -> Aside                                   // the same for one supplier's bills, and the most it may be
all_set_aside() -> i128                                                     // money that is set aside now, for all bills
batch(batch_root: BytesN<32>) -> Option<Batch>
change(payee_hash: BytesN<32>) -> Option<Change>
repeat(key: BytesN<32>) -> Option<Repeat>                                   // unused repeat approval
linked_by(payee_hash: BytesN<32>) -> Option<Address>                        // who vouched: that approval alone does not pay
vouched(payee_hash: BytesN<32>) -> Option<Vouch>                            // while the code is not used
approver_change(remove: Option<Address>, add: Option<Person>) -> Option<ApproverChange>
left_for_one() -> i128                                                      // largest batch one person may approve alone now
config() -> Config
line_hash(line: Line) -> BytesN<32>                                         // the hash the contract expects

struct Line   { keys: Vec<BytesN<32>>, seq: u32, payee_hash: BytesN<32>, amount: i128, due: u64, proof: Vec<BytesN<32>> }   // 1 to 20 keys; not paid before `due`
struct Aside { most: i128, now: i128 }
struct PassedOn { batch_root: BytesN<32>, round: u32, payee_hash: BytesN<32>, from: Address, joined: u32, due: u64, least: i128, locked: bool, sent: i128, parts: Vec<Part> }     // from: the supplier's address then; joined: invoices of the bill; locked: the money is set aside; sent: paid parts
struct Part   { to: Address, amount: i128 }
struct Paid   { total: i128, count: u32, last_seq: u32, joined: u32 }       // joined: invoices in the first payment
struct Batch  { total: i128, count: u32, expires: u64, first: Address, second: Option<Address>, needs_two: bool,
                paid_total: i128, paid_count: u32, cancelled: bool, signed_over: bool, round: u32 }     // round: how often the approvals started again
struct Person { address: Address, page: Address }                           // approves only when the two differ
struct Vouch  { by: Address, code: BytesN<32> }
struct Change { new: Address, by: Address, ready_at: u64 }
struct ApproverChange { by: Address, second: Option<Address>, ready_at: Option<u64> }           // None: waits for a second approver
struct Repeat { seq: u32, amount: i128, payee_hash: BytesN<32>, approver: Address }
struct Config { people: Vec<Person>, token: Address, limit: i128, change_wait: u64, window: u64, paused: bool }
```

## Hashes the server makes (off chain)

`LP(x)` = 4-byte big-endian length, then the UTF-8 bytes. `salt` = 32 random bytes per company.

```
payee_hash = HMAC-SHA256(salt, LP("payee") || LP(company) || LP(supplier id))
key        = HMAC-SHA256(salt, LP("key") || LP(company) || LP(supplier id) || LP(invoice))
```

* `invoice` is uppercased, then reduced to A-Z and 0-9. **If nothing is left, hold the line.** Then these words are taken off its start when a digit follows: `INVOICE, INV, BILL, RECHNUNG, RG, FACTURE, FACTURA, FATTURA, FATURA, FACTUUR, FAKTUUR, FAKTURA, NUMBER, NUMMER, NUM, NO, NR, REF`. Then O becomes 0, I and L become 1, and zeros at the start go. So `INV-2026/0417`, `inv 2026/0417` and `2026/0417` are one invoice. As a second guard send 32 zero bytes as the key: the contract refuses it (`NoReference`). The contract cannot see whether a real key came from an empty reference.
* **The salt must never change and must be backed up.** With another salt an old invoice looks new and can be paid again.
* The contract treats both values as opaque.
* **So "paid once" counts for each `supplier id`, not for each company in the world.** A server that gives one supplier two ids can pay the same invoice under both, and the contract cannot see it. Give a supplier one id for life. BankFile uses the first bank account as the id, joins later accounts of the same supplier to it (`known` in `server/bankfile/orders.py`), and holds a line whose invoice number is known under another id when the name or the amount is close (`_paid_elsewhere` in `server/bankfile/judging.py`).

## Batch root

```
leaf = SHA256(0x00 || number of keys (u32, 4 bytes BE) || every key in order || seq (u32, 4 bytes BE) || payee_hash || amount (i128, 16 bytes BE)
              || due (u64, 8 bytes BE) || XDR(ScVal address of the payee) || XDR(ScVal address of the token))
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

## People, and the key of the page

* A person has an `address`, usually a wallet, and a `page`: the key that the company's own page made in that person's browser. **Both sign every call.** So a signature that a wallet gives on another page, also one on the company's own server, is refused.
* Somebody whose two are the same has no wallet. That person may `vouch`, and nothing else.
* Every address belongs to one person, once. There are always two approvers or more.
* `approve` asks both for `(batch_root, total, count, expires, approver)`. Nobody signs for `lines`: the root fixes them.

## Letting a supplier in

* `vouch` says who ordered from the supplier and holds the public half of a code (ed25519). The other half goes to the supplier in a private link. A new code replaces the old one.
* The supplier signs `XDR(ScVal address of this contract) || payee_hash || XDR(ScVal address to be paid at)` with the code, and the transaction with that address. `link_payee` checks both and uses the code up. Without a code nobody can let a supplier in: not the server, not two approvers.
* The first address counts at once. When the supplier has one already, the new one waits like any other change, and who vouched must still be one of the people when it is applied.

## Who may approve, and how much

* **One person alone** may approve batches up to `limit` within any `window` seconds. All batches approved by one person count together, whoever approved them. Counting each person or each supplier alone would let two people split a payment, or one person split it over two suppliers' batches.
* The first approval decides. A batch that fits into what is left is counted, and one person is enough. A batch that does not fit needs two people, and is not counted. The decision stays until the batch expires or is cancelled.
* The time that counts is the approval, not the payment. An approval can be paid until it expires, so approvals of several windows can be paid on one day.
* What was counted stays counted for the whole window, also if the batch is cancelled or a second person approves it too.
* With `limit = 0` every batch needs two people. After 100 batches approved alone within a window, further ones need two.
* **It is a limit per window, not per supplier.** One person can still pay `limit` in every window. Choose the limit as what the company can afford to lose in that time.
* **Approvals count only while the signer is an approver**, checked at each `pay`, except for a bill that was passed on already. This holds for batches, `approve_repeat`, requested changes and votes to resume. If only one of two approvals is left, another approver calls `approve` with the same numbers. If none is left, the batch starts again and is counted again.
* **Who vouched is not enough.** A line needs an approval by a present approver other than the one who vouched for its supplier last. Otherwise one person could let an own wallet in and pay it. Two approvals always satisfy this. It holds after the supplier moves to a new address too.
* **The approval that completes a batch can pay it:** give it the `lines`. If one of them cannot be paid the whole call is refused, so simulate first and approve alone if need be.
* The contract knows keys, not people. An approver who was given a new wallet counts as another person, so review the suppliers they vouched for.
* **Changing the approvers:** two approvers make the same request, `change_wait` passes, then anyone applies it. A new person must sign that step with both keys, which shows that they work. There are never fewer than two approvers.
* A removed address can never come back, so its old approvals cannot come back to life. That person needs a new wallet. Only the same address with another `page` may take its own place: a person who goes on in another browser. What that person signed before still counts.
* These three calls also work while paused, and the person to be removed cannot cancel. So a stolen key cannot prevent its own removal. **This needs three or more approvers:** of two, neither can remove the other alone.
* Suppliers that a removed person vouched for stay. Check them. A code that the person sent and nobody used is dead.

### Who may call what

Tried on testnet as a stranger, the server, one approver and a removed approver: `testnet/who_may_call.py`, 147 checks of 147, as below.

| Function | Stranger, server or removed approver | One approver alone |
|---|---|---|
| `vouch` | refused | sets a code, lets nobody in |
| `link_payee` | works only with the code, and only with the signature of the address | the same |
| `request_change` | refused; only the supplier's present address may | refused |
| `request_approver_change` | refused | first of two, no wait starts |
| `apply_change`, `apply_approver_change` | works once it was asked for and the wait is over | the same |
| `cancel_change`, `cancel_approver_change`, `cancel`, `pause` | refused (the supplier's present address may use the first) | works; not against one's own removal |
| `approve` | refused | enough only within what is left of the limit |
| `approve_repeat` | refused | only for a batch whose first approver is someone else |
| `assign`, `assign_waiting` | refused; only the supplier's present address may | refused |
| `pass_on` | refused; only who has a part of the bill may | refused |
| `lock` | works for a bill whose parts wait, when the contract holds enough | the same |
| `pay_part` | works from the bill's day on, and pays only who has the part | the same |
| `allow_set_aside` | refused | lowers it; first of two to raise it |
| `offer` | refused; only the supplier's present address may | refused |
| `pay_early` | refused | pays what the supplier offered, and only for an approved bill |
| `pay` | works for lines that are approved, and pays only the linked supplier, and whoever it paid with the bill | the same; own approval alone does not pay a supplier they vouched for |
| `resume` | refused | first of two, still paused |
| views | the same answer for everybody | the same |
| `__constructor` | refused after set-up | refused after set-up |

The server cannot use an approver's signature for another batch, or a second time.

## Rules the server must know

* First payment on every key of a line: `seq = 1`. Later ones: `seq = paid(key).last_seq + 1`, after `approve_repeat` for that exact key, seq, amount and payee, by someone other than the batch's `first` approver. A new `approve_repeat` replaces the old one.
* `approve` is one call per person. The second call must repeat the same total, count and expires.
* `expires` must be in the future and at most 180 days ahead. `pay` works while `now < expires`, for a line from its `due` on.
* An expired or cancelled root can be approved again; approvals start from zero, lines already paid stay paid. After a cancel a bill needs all its approvals again, also when a supplier paid with it, and the parts that were locked count as paid from it.
* A batch may be paid in several `pay` calls. The sum and number of lines can never pass the approved total and count, and must match them when the last line is paid.
* While paused only `resume`, `cancel`, `cancel_change`, `pause`, the three calls that change people, `allow_set_aside`, and views work. `pass_on` and `pay_part` work again for a bill 7 days after its day.
* The money goes to the payee's address with a number inside (muxed): the first 8 bytes of the line's first key. The token's transfer event shows it as `to_muxed_id`.
* One bad line refuses the whole `pay` call. Simulate first, drop or hold the bad line, send the rest. A payee with no trustline for the token fails inside the token contract, with that contract's error.
* **After a crash:** a key counts as paid at `seq` when `paid(key).last_seq >= seq`. Never decide from the server's own records. If every key of a line is paid, do not send the line. If only some are, another line paid them: hold it. Sending a paid line again is refused.
* **A resource fee can pass 429 lumens**, the most a plain transaction can carry. Such a transaction must be sent inside a fee bump; `Testnet.send` in `testnet/bankfile_client.py` shows how.
* **Signing with two keys:** testnet simulation returns credentials of type `ADDRESS_V2`. Read them from `credentials.address_v2`, not only `credentials.address`, or the entry goes out unsigned and fails with `Error(Auth, InvalidAction)`.
* **With `assign` a supplier pays others with its bill, each with a part, at full value.** The supplier signs. All parts together are never more than the bill, none is smaller than one twentieth of the bill, so 20 fit at most, and none can be taken back. **The contract sets the money aside in the same call.** If it does not hold enough beyond what is set aside already, `assign` is refused (`NotCovered`). If two approvers have not allowed so much, it is refused too (`OverAsideLimit`): one supplier could otherwise lock the company's cash for months. From then on every other payment that would touch that money is refused the same way, also one that all approvers signed, to the company itself. When the bill is paid, `pay` sends every part where it was promised, and the rest to the supplier's present address. The contract keeps the root and the address that the bill was approved with. So `pay` pays it under that root also when the approval ends, an approver who gave it leaves, or the supplier moves. **A cancel stops the bill:** `pay` and `assign` refuse it, and each part that is locked already is paid alone, with `pay_part`.
* **With `assign_waiting` the money may come later.** If the contract does not hold enough for all parts of the bill, they wait: `set_aside(key).locked` is false, and nothing is promised. They can be passed on like others. `lock` sets the money aside for all of them at once. Anyone may call it, such as a server right after a customer paid, and it needs what `pay` needs: enough approvals, not expired, not cancelled, not paused, and the limit. If nobody calls it before the bill's day, `pay` pays them with the bill. A cancel or the end of the approval ends them for good: they do not come back when the same root is approved again. In a bill with locked parts, a further part must be covered at once.
* **Whoever has a part pays on with it: `pass_on`.** At full value, as often as it likes, and that one can do the same. Two parts of one bill for the same address become one part. Nobody of the company signs, because it agreed to the bill already.
* **Each part is paid alone too: `pay_part`,** from the bill's day on. So nobody waits for the rest of the bill. A part whose wallet refuses the token stays set aside while `pay` pays everybody else.
* **The parts stay with the invoices.** If the company approves the same invoices again in another batch, for less than the parts, paid ones included, its payment is refused (`BadAmount`). Approved together with other invoices it is refused (`AssignedApart`), because nobody could say who gets what. A second payment that two people allow (`approve_repeat`) goes to the supplier.
* **`will_pay` is an answer for now.** An approver can still cancel after it. What is set aside for somebody can only be held up by a pause, until 7 days after the bill's day at most, or by that one's own wallet. `set_aside` names every part, so whoever gets one can look.
* **A bill can be paid before its day, for less.** The program BankFile does not use this. The supplier signs `offer`, for that bill and that sum. An approver signs `pay_early` with the same sum. The bill is then paid for good, and `payment` and `paid` show what was really paid. A new offer replaces the old one, and an offer ends with the approval that it was made for: a cancel or an expiry ends it for good, also when the same root is approved again. The company and the supplier are alone in it: nobody else gets a part.
* **Ask `paid`, never read the ledger entry yourself.** An archived record can look missing to a program that reads entries directly. The contract and its views always see it.
* Unspent money leaves only as a payment. To take it back, let the company's own address in as a payee and pay it.

## Errors (`Error(Contract, #n)`)

| n | Name | Meaning |
|---|---|---|
| 1 | BadSetup | fewer than 2 approvers, an address twice, negative limit, no wait or no window |
| 2 | NotApprover | that person may not do this, or someone who asked for this or vouched was removed |
| 3 | Paused | |
| 4 | BadAmount | zero or negative amount, total or count; more than what is left of a bill or a part; or a bill for less than its parts |
| 5 | Overflow | |
| 6 | NoReference | no keys, or a key of 32 zero bytes |
| 8 | NotLinked | payee has no address |
| 9 | SamePerson | a different person must sign |
| 10 | NoChange | no change is waiting |
| 11 | ChangePending | another change is waiting; cancel it first |
| 12 | TooEarly | the wait is not over, the second approver is missing, or the bill's day has not come |
| 13 | BadAddress | new address is the current one or this contract; a bill is passed on to this contract or to who has it; or it belongs or belonged to a person; or no address was given |
| 14 | BatchNotFound | |
| 15 | BatchExpired | |
| 16 | BatchCancelled | |
| 17 | BadExpiry | in the past or more than 180 days ahead |
| 18 | BatchMismatch | second approval names other numbers, or the last line does not complete the total |
| 19 | SecondApprovalNeeded | too few approvals by people who are approvers now |
| 20 | LineNotInBatch | keys, their order, seq, payee, address, token, amount or due day differs from what was approved |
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
| 31 | OnlyLinkerApproved | the only present approver of the batch vouched for the line's supplier; another approver must approve too |
| 32 | NotVouched | nobody said that they ordered from this supplier, or the code is used |
| 33 | NothingToAssign | that address has no part of the bill; or the bill is paid, not approved, cancelled, expired (when nobody was paid with it yet) or used up, or payments are paused |
| 34 | AssignedApart | a supplier paid with these invoices together with others, or apart: pay them the way they were approved then |
| 35 | NoOffer | the supplier did not offer this sum for this approval, or offers another one now |
| 36 | NotCovered | the contract does not hold enough beyond what is set aside for parts of bills |
| 37 | OverAsideLimit | two approvers have not allowed so much to be set aside for this supplier |
| 38 | PartTooSmall | a part, or what would stay of one, is less than one twentieth of the bill |

## Events

First topic is the name; `*` marks further topics; the rest is a map. A field without a value (`ready_at`, `remove` or `add`) is left out of the map.

`payment(payee_hash*, keys, seq, amount)`, `batch_approved(batch_root*, approver, total, count, expires, ready)`,
`batch_cancelled(batch_root*, approver)`, `repeat_approved(key*, seq, amount, payee_hash, approver)`,
`vouched(payee_hash*, by)`, `payee_linked(payee_hash*, address, by)`, `change_requested(payee_hash*, new, by, ready_at)`,
`assigned(to*, keys, amount, locked)` for `assign`, `assign_waiting` and `pass_on`, `locked(keys, amount)`, `part_paid(to*, keys, amount)`, `aside_allowed(payee_hash*, most, approver)`, `offered(key*, amount)`, `change_applied(payee_hash*, address)`, `change_cancelled(payee_hash*, by)`,
`approver_change_requested(remove, add, by, ready_at)`, `approver_change_applied(remove, add)`, `approver_change_cancelled(remove, add, by)`, `pause_changed(paused, approver)`.

A refused call changes nothing, so it leaves no event: the error code is the record. RPC servers keep events for a limited time; use `paid` for the truth.

## Why it is made this way

* No approver can choose where a supplier is paid. A thief who fools the approvers gains nothing; he would have to be the contact that a colleague ordered with.
* A waiting change can be cancelled. The wait protects nobody unless someone can stop a wrong change.
* Keys are made with a secret (HMAC), not with a plain hash. Invoice numbers are easy to guess, so anyone could test a plain hash.

## Deployed test copy

| | |
|---|---|
| Network | Stellar testnet |
| Contract | `CDYJALDVKGO7QEF3Y2VKEKMX55VYX4M3AWWDUVBHS7CVLLPR6PTYGMMT` |
| Token | the demo's test euro, `CC67WVMVLORZQLZPVLC34D2XT53WHGV5QRGSROYJGNHOLT4HLRCUOU7K` |
| Code | `wasm/bankfile.wasm`, 48,979 bytes, SHA-256 `da832a32d345d4f58f41cd740481b899aa53dbdd1e2a7bf4e1a550e204ea6fc4` |

Its approvers were throwaway keys that no longer exist. Deploy your own copy to use it.

## Rent

Nearly all of a payment's cost is rent for the new paid record. The contract pays for the shortest life the network allows and renews nothing.

* An entry that nobody uses for 7 days on testnet (120 on mainnet) is archived. The call that needs it later restores it and pays about as much as for a new record. Simulating before sending does this by itself.
* **An archived record cannot look unpaid.** The network runs no call on it before it is restored.

**What is shown:** a unit test lets every record be archived and then tries to pay again: refused (`rule8_an_archived_paid_record...`). On testnet a paid record was left alone for 7 days, the shortest life. On 30 December 2026 the network had archived it, and a second payment was refused: AlreadyPaid. To repeat it until 19 January 2027: `python testnet/archived_record.py check testnet/archived_record.json`.

## Limits and costs, measured on testnet on 27 and 31 December 2026

| Invoices per line | Most lines in one transaction | What stops it | Cost of that transaction |
|---|---|---|---|
| 1 | 30 | the budget of a transaction | 0.170 lumens |
| 2 | 28 | the budget of a transaction | 0.303 lumens |
| 20 | 9 | more than 400 ledger entries | 0.933 lumens |

The table is of 31 December, with the contract above; the costs below are of 27 December. Each line went to a different supplier with a normal account. Use at most 25 lines per call, and fewer when lines carry many invoices: a call that must also restore archived suppliers writes more entries.

* A bill with 20 parts is paid in one transaction, for 0.012 lumens.
* 25 lines: 0.080 lumens, 4.9 seconds. One line paid with the last approval: 0.009 lumens, 4.9 seconds.
* **On mainnet a payment costs more, because a record lives 120 days there and 7 here.** The rent of these 25 lines times 120/7 makes 1.1 lumens. In the same way the example in the README costs 0.15 lumens for its payment and 0.11 for letting its supplier in (`vouch` and `link_payee`). That is worked out, not measured. On 28 December 2026 the settings of both networks gave mainnet the lower price per day, 1000 against 1194 for each KB, so this is on the high side.
* **Rent changes.** Above a set amount of stored data the network raises it steeply. On 22 December 2026 testnet was above it, and the same 25 lines cost 31.5 to 69 lumens.

## Build and test

```
cargo test                                   # 123 tests
./build.sh                                   # writes wasm/, needs stellar-cli 30.0.1
pip install -r testnet/requirements.txt
python testnet/run_testnet.py result.json    # every rule, about 20 minutes, makes its own keys
python testnet/who_may_call.py result.json   # every function as four callers, about 10 minutes
```

Built against Protocol 30: soroban-sdk 30.0.0 and stellar-cli 30.0.1.
