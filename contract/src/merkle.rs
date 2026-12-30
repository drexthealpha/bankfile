//! Ties each payment line to the batch root that people approved.
//!
//! Lines and inner nodes start with different bytes, so an inner node can
//! never be passed off as a line.

use soroban_sdk::{xdr::ToXdr, Address, Bytes, BytesN, Env};

use crate::types::Line;

const LEAF: u8 = 0;
const NODE: u8 = 1;

/// Hash of everything that decides where the money goes and how much.
pub fn leaf(env: &Env, line: &Line, payee: &Address, token: &Address) -> BytesN<32> {
    let mut data = Bytes::from_array(env, &[LEAF]);
    data.extend_from_array(&line.keys.len().to_be_bytes());
    for key in line.keys.iter() {
        data.extend_from_array(&key.to_array());
    }
    data.extend_from_array(&line.seq.to_be_bytes());
    data.extend_from_array(&line.payee_hash.to_array());
    data.extend_from_array(&line.amount.to_be_bytes());
    data.extend_from_array(&line.due.to_be_bytes());
    data.append(&payee.to_xdr(env));
    data.append(&token.to_xdr(env));
    env.crypto().sha256(&data).to_bytes()
}

/// Hash of two neighbours, smaller one first, so a proof needs no positions.
pub fn node(env: &Env, a: &BytesN<32>, b: &BytesN<32>) -> BytesN<32> {
    let (low, high) = if a < b { (a, b) } else { (b, a) };
    let mut data = [NODE; 65];
    data[1..33].copy_from_slice(&low.to_array());
    data[33..].copy_from_slice(&high.to_array());
    env.crypto()
        .sha256(&Bytes::from_array(env, &data))
        .to_bytes()
}

/// The root reached from `leaf` through `line.proof`.
pub fn root(env: &Env, leaf: BytesN<32>, line: &Line) -> BytesN<32> {
    line.proof
        .iter()
        .fold(leaf, |hash, sibling| node(env, &hash, &sibling))
}
