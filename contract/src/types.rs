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
}

/// Where a supplier is paid, and who alone said so.
#[contracttype]
#[derive(Clone, Debug, PartialEq)]
pub struct Payee {
    pub address: Address,
    // The approver who linked the supplier. `None` once two approvers agreed
    // on an address.
    pub linked_by: Option<Address>,
}

/// A waiting change of a supplier's address.
#[contracttype]
#[derive(Clone, Debug, PartialEq)]
pub struct Change {
    pub new: Address,
    // The supplier's old address, or the first of two approvers.
    pub by: Address,
    pub second: Option<Address>,
    // When the change may be applied. `None` until a second approver agrees.
    pub ready_at: Option<u64>,
}

/// A waiting change of the approvers. What it changes is in its key.
#[contracttype]
#[derive(Clone, Debug, PartialEq)]
pub struct ApproverChange {
    pub by: Address,
    pub second: Option<Address>,
    // As in `Change`.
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

/// Company settings. Only `approvers` and `paused` can change after setup.
#[contracttype]
#[derive(Clone, Debug, PartialEq)]
pub struct Config {
    pub approvers: Vec<Address>,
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
    // Who to remove and who to add.
    ApproverChange(Option<Address>, Option<Address>),
    // Set for an address that was an approver and may not be one again.
    Removed(Address),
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
    AlreadyLinked = 7,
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
    pub approver: Address,
}

#[contractevent]
pub struct ChangeRequested {
    #[topic]
    pub payee_hash: BytesN<32>,
    pub new: Address,
    pub by: Address,
    pub ready_at: Option<u64>,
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
    pub add: Option<Address>,
    pub by: Address,
    pub ready_at: Option<u64>,
}

#[contractevent]
pub struct ApproverChangeApplied {
    pub remove: Option<Address>,
    pub add: Option<Address>,
}

#[contractevent]
pub struct ApproverChangeCancelled {
    pub remove: Option<Address>,
    pub add: Option<Address>,
    pub by: Address,
}
