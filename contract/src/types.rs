//! Stored data, call arguments, errors and events.

use soroban_sdk::{contracterror, contractevent, contracttype, Address, BytesN, Vec};

/// One payment line of an approved batch.
#[contracttype]
#[derive(Clone, Debug, PartialEq)]
pub struct Line {
    // One keyed hash of company, supplier and invoice reference per invoice.
    pub keys: Vec<BytesN<32>>,
    // 1 for the first payment on every key. One higher for each later payment,
    // which must name a single key.
    pub seq: u32,
    // Keyed hash of the supplier.
    pub payee_hash: BytesN<32>,
    pub amount: i128,
    // Not paid before this time.
    pub due: u64,
    // Sibling hashes from this line up to the batch root.
    pub proof: Vec<BytesN<32>>,
}

/// What has been paid on one key.
#[contracttype]
#[derive(Clone, Debug, PartialEq)]
pub struct Paid {
    pub total: i128,
    pub count: u32,
    pub last_seq: u32,
    // How many invoices the first payment covered. Above 1, `total` is shared.
    pub joined: u32,
}

/// An approved batch and how much of it has been paid.
#[contracttype]
#[derive(Clone, Debug, PartialEq)]
pub struct Batch {
    pub total: i128,
    pub count: u32,
    pub expires: u64,
    pub first: Address,
    pub second: Option<Address>,
    // Fixed at the first approval, from what was approved before it.
    pub needs_two: bool,
    pub paid_total: i128,
    pub paid_count: u32,
    pub cancelled: bool,
    // Money is locked for others whom a supplier paid with a bill of it. That
    // bill then stays approved until somebody cancels.
    pub signed_over: bool,
    // One higher each time the approvals start again, such as after a cancel.
    // Offers and waiting parts count only in the round that they were made in.
    pub round: u32,
}

/// Someone of the company, and the key that only the company's own page has.
///
/// A person signs with both. So a page from anywhere else, such as one that a
/// thief put on the company's server, gets a signature that is worth nothing.
/// Someone with a wallet (`address` is not `page`) may approve payments. The
/// others may only vouch for a supplier.
#[contracttype]
#[derive(Clone, Debug, PartialEq)]
pub struct Person {
    pub address: Address,
    pub page: Address,
}

/// Where a supplier is paid, and who vouched for that.
#[contracttype]
#[derive(Clone, Debug, PartialEq)]
pub struct Payee {
    pub address: Address,
    pub linked_by: Address,
}

/// Who ordered from a supplier, and the code that this person sent to the
/// contact of the order. Only who has the code can say where to pay.
#[contracttype]
#[derive(Clone, Debug, PartialEq)]
pub struct Vouch {
    pub by: Address,
    // The public half. The other half is in the link that was sent.
    pub code: BytesN<32>,
}

/// What somebody gets of a bill that was used to pay it.
#[contracttype]
#[derive(Clone, Debug, PartialEq)]
pub struct Part {
    pub to: Address,
    pub amount: i128,
}

/// An unpaid bill that its supplier paid with. What was agreed then stays, also
/// when the supplier moves or an approver leaves.
#[contracttype]
#[derive(Clone, Debug, PartialEq)]
pub struct PassedOn {
    pub batch_root: BytesN<32>,
    pub round: u32,
    // Whose bill it is: how much may be locked is set for each supplier.
    pub payee_hash: BytesN<32>,
    // Where the supplier was paid when it signed the first part.
    pub from: Address,
    // How many invoices the bill covers. The parts are of all of them together.
    pub joined: u32,
    // The day of the bill. Each part can be paid from then on.
    pub due: u64,
    // No part is smaller: a twentieth of the bill, so a bill has twenty at most.
    pub least: i128,
    // Whether the contract keeps the money for the parts. If not, they wait for
    // it: see `lock`.
    pub locked: bool,
    // How much of the parts is paid.
    pub sent: i128,
    // The unpaid ones. With `sent` never more than the bill. The rest is the supplier's.
    pub parts: Vec<Part>,
}

/// A waiting change of a supplier's address.
#[contracttype]
#[derive(Clone, Debug, PartialEq)]
pub struct Change {
    pub new: Address,
    // The supplier's old address, or who vouched for the new one.
    pub by: Address,
    // When the change may be applied.
    pub ready_at: u64,
}

/// A waiting change of the people. What it changes is in its key.
#[contracttype]
#[derive(Clone, Debug, PartialEq)]
pub struct ApproverChange {
    pub by: Address,
    pub second: Option<Address>,
    // `None` until a second approver agrees.
    pub ready_at: Option<u64>,
}

/// Permission for one more payment on a key that was already paid.
#[contracttype]
#[derive(Clone, Debug, PartialEq)]
pub struct Repeat {
    pub seq: u32,
    pub amount: i128,
    pub payee_hash: BytesN<32>,
    pub approver: Address,
}

/// Company settings. `token`, `limit` and the times never change after setup.
#[contracttype]
#[derive(Clone, Debug, PartialEq)]
pub struct Config {
    pub people: Vec<Person>,
    pub token: Address,
    // The most that may be approved by one person alone within `window`.
    pub limit: i128,
    // Seconds between a requested change, of a supplier's address or of the
    // approvers, and its use.
    pub change_wait: u64,
    // Seconds over which `limit` is counted.
    pub window: u64,
    pub paused: bool,
}

/// The money that is set aside for parts of one supplier's bills.
#[contracttype]
#[derive(Clone, Debug, PartialEq)]
pub struct Aside {
    // How much two approvers allow. Zero until they do.
    pub most: i128,
    pub now: i128,
}

#[contracttype]
pub enum DataKey {
    Config,
    // The first approver who asked to resume.
    ResumeVote,
    Paid(BytesN<32>),
    Batch(BytesN<32>),
    Payee(BytesN<32>),
    Change(BytesN<32>),
    Repeat(BytesN<32>),
    // Batches approved by one person within the window.
    Alone,
    Vouch(BytesN<32>),
    // Hash of who to remove and who to add: a key has little room.
    ApproverChange(BytesN<32>),
    // Set for an address that belonged to a person and may not again.
    Removed(Address),
    // `PassedOn`: whom a supplier paid with an unpaid invoice.
    Assigned(BytesN<32>),
    // All the money that unpaid parts of bills are owed. No other payment takes it.
    SetAside,
    // `Aside`: the same for the bills of one supplier, and the most it may be.
    AsideOf(BytesN<32>),
    // The first approver who asked for a higher limit for it, and how much.
    AsideVote(BytesN<32>),
    // What a supplier takes for an invoice that is paid now.
    Offer(BytesN<32>),
}

#[contracterror]
#[derive(Copy, Clone, Debug, PartialEq, Eq, PartialOrd, Ord)]
#[repr(u32)]
pub enum Error {
    BadSetup = 1,
    NotApprover = 2,
    Paused = 3,
    BadAmount = 4,
    Overflow = 5,
    NoReference = 6,
    NotLinked = 8,
    SamePerson = 9,
    NoChange = 10,
    ChangePending = 11,
    TooEarly = 12,
    BadAddress = 13,
    BatchNotFound = 14,
    BatchExpired = 15,
    BatchCancelled = 16,
    BadExpiry = 17,
    BatchMismatch = 18,
    SecondApprovalNeeded = 19,
    LineNotInBatch = 20,
    AlreadyPaid = 21,
    RepeatNotApproved = 22,
    BadSequence = 23,
    OverBatchTotal = 24,
    NoLines = 25,
    NotPaused = 26,
    AlreadyApproved = 27,
    TooManyKeys = 28,
    RepeatedKey = 29,
    TooFewApprovers = 30,
    OnlyLinkerApproved = 31,
    NotVouched = 32,
    NothingToAssign = 33,
    AssignedApart = 34,
    NoOffer = 35,
    NotCovered = 36,
    OverAsideLimit = 37,
    PartTooSmall = 38,
}

#[contractevent]
pub struct Payment {
    #[topic]
    pub payee_hash: BytesN<32>,
    pub keys: Vec<BytesN<32>>,
    pub seq: u32,
    pub amount: i128,
}

#[contractevent]
pub struct BatchApproved {
    #[topic]
    pub batch_root: BytesN<32>,
    pub approver: Address,
    pub total: i128,
    pub count: u32,
    pub expires: u64,
    // True when no further approval is needed.
    pub ready: bool,
}

#[contractevent]
pub struct BatchCancelled {
    #[topic]
    pub batch_root: BytesN<32>,
    pub approver: Address,
}

#[contractevent]
pub struct RepeatApproved {
    #[topic]
    pub key: BytesN<32>,
    pub seq: u32,
    pub amount: i128,
    pub payee_hash: BytesN<32>,
    pub approver: Address,
}

#[contractevent]
pub struct PayeeLinked {
    #[topic]
    pub payee_hash: BytesN<32>,
    pub address: Address,
    pub by: Address,
}

#[contractevent]
pub struct Vouched {
    #[topic]
    pub payee_hash: BytesN<32>,
    pub by: Address,
}

#[contractevent]
pub struct ChangeRequested {
    #[topic]
    pub payee_hash: BytesN<32>,
    pub new: Address,
    pub by: Address,
    pub ready_at: u64,
}

#[contractevent]
pub struct ChangeApplied {
    #[topic]
    pub payee_hash: BytesN<32>,
    pub address: Address,
}

#[contractevent]
pub struct ChangeCancelled {
    #[topic]
    pub payee_hash: BytesN<32>,
    pub by: Address,
}

#[contractevent]
pub struct PauseChanged {
    pub paused: bool,
    pub approver: Address,
}

#[contractevent]
pub struct ApproverChangeRequested {
    pub remove: Option<Address>,
    pub add: Option<Person>,
    pub by: Address,
    pub ready_at: Option<u64>,
}

#[contractevent]
pub struct ApproverChangeApplied {
    pub remove: Option<Address>,
    pub add: Option<Person>,
}

#[contractevent]
pub struct ApproverChangeCancelled {
    pub remove: Option<Address>,
    pub add: Option<Person>,
    pub by: Address,
}

#[contractevent]
pub struct Assigned {
    #[topic]
    pub to: Address,
    pub keys: Vec<BytesN<32>>,
    pub amount: i128,
    // False: it waits until the company holds the money.
    pub locked: bool,
}

#[contractevent]
pub struct Locked {
    pub keys: Vec<BytesN<32>>,
    pub amount: i128,
}

#[contractevent]
pub struct PartPaid {
    #[topic]
    pub to: Address,
    pub keys: Vec<BytesN<32>>,
    pub amount: i128,
}

#[contractevent]
pub struct AsideAllowed {
    #[topic]
    pub payee_hash: BytesN<32>,
    pub most: i128,
    pub approver: Address,
}

#[contractevent]
pub struct Offered {
    #[topic]
    pub key: BytesN<32>,
    pub amount: i128,
}
