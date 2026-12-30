//! The practice ledger of the server follows the same rules as this contract.
//!
//! `same_rules.txt` holds random steps of 40 companies with the practice
//! ledger's answers. `server/tests/test_same_rules.py` makes the file.

use super::*;

const TOLD: &str = include_str!("same_rules.txt");

/// A company whose people, addresses and batches are known by number.
struct Story {
    company: Company,
    // 0 to 5 are people, 6 to 10 are addresses of suppliers, 11 and 12 who get parts of bills.
    addresses: StdVec<Address>,
    batches: StdVec<(BytesN<32>, Vec<Line>, u64)>,
    lines: StdVec<(Line, Address)>,
}

impl Story {
    fn new(funds: i64) -> Self {
        let company = Company::just_opened(funds.into());
        let mut addresses = std::vec![
            company.alice.clone(),
            company.bob.clone(),
            company.carol.clone()
        ];
        addresses.resize_with(13, || Address::generate(&company.env));
        Story {
            company,
            addresses,
            batches: StdVec::new(),
            lines: StdVec::new(),
        }
    }

    fn who(&self, n: i64) -> &Address {
        &self.addresses[n as usize]
    }

    fn change(&self, remove: i64, add: i64) -> (Option<Address>, Option<Person>) {
        let remove = (remove >= 0).then(|| self.who(remove).clone());
        let add = (add >= 0).then(|| match add {
            // Person 5 has no wallet.
            5 => Person {
                address: self.who(5).clone(),
                page: self.who(5).clone(),
            },
            _ => with_page(self.who(add)),
        });
        (remove, add)
    }

    /// A line and the address that its supplier had when the batch was made.
    fn add_line(&mut self, keys: &str, n: &[i64]) {
        let keys: StdVec<u8> = keys.split('+').map(|k| k.parse().unwrap()).collect();
        let line = Line {
            seq: n[0] as u32,
            due: n[4] as u64,
            ..self.company.joined_line(&keys, n[1] as u8, n[2].into())
        };
        self.lines.push((line, self.who(n[3]).clone()));
    }

    fn add_batch(&mut self, expires: i64) {
        let env = &self.company.env;
        let token = &self.company.token.address;
        let told = core::mem::take(&mut self.lines);
        let leaves: StdVec<_> = told
            .iter()
            .map(|(line, to)| merkle::leaf(env, line, to, token))
            .collect();
        let mut lines: StdVec<Line> = told.into_iter().map(|(line, _)| line).collect();
        let root = match &leaves[..] {
            [one] => one.clone(),
            [a, b] => {
                lines[0].proof.push_back(b.clone());
                lines[1].proof.push_back(a.clone());
                merkle::node(env, a, b)
            }
            _ => unreachable!("the file has one or two lines in a batch"),
        };
        let lines = Vec::from_slice(env, &lines);
        self.batches.push((root, lines, expires as u64));
    }

    /// Does one step. True when the contract accepts it.
    fn does(&self, name: &str, n: &[i64]) -> bool {
        let Company { env, contract, .. } = &self.company;
        let hash = |n: i64| self.company.hash(n as u8);
        match name {
            "wait" => {
                let now = env.ledger().timestamp();
                env.ledger().set_timestamp(now + n[0] as u64);
                true
            }
            "vouch" => {
                let code = SigningKey::from_bytes(&[CODE; 32]).verifying_key();
                let code = BytesN::from_array(env, code.as_bytes());
                contract
                    .try_vouch(&hash(n[0]), &code, self.who(n[1]))
                    .is_ok()
            }
            "link" => {
                let to = self.who(n[1]);
                let signed = self.company.coded(CODE, n[0] as u8, to);
                contract.try_link_payee(&hash(n[0]), to, &signed).is_ok()
            }
            "move" => contract
                .try_request_change(&hash(n[0]), self.who(n[1]))
                .is_ok(),
            "moved" => contract.try_apply_change(&hash(n[0])).is_ok(),
            "stay" => contract
                .try_cancel_change(&hash(n[0]), self.who(n[1]))
                .is_ok(),
            "ask" | "veto" | "replace" => {
                let (remove, add) = self.change(n[0], n[1]);
                match name {
                    "ask" => contract
                        .try_request_approver_change(&remove, &add, self.who(n[2]))
                        .is_ok(),
                    "veto" => contract
                        .try_cancel_approver_change(&remove, &add, self.who(n[2]))
                        .is_ok(),
                    _ => contract.try_apply_approver_change(&remove, &add).is_ok(),
                }
            }
            "approve" => {
                let (root, lines, expires) = &self.batches[n[0] as usize];
                let total = lines.iter().map(|line| line.amount).sum();
                let later = self.company.later();
                contract
                    .try_approve(root, &total, &lines.len(), expires, self.who(n[1]), &later)
                    .is_ok()
            }
            "cancel" => {
                let root = &self.batches[n[0] as usize].0;
                contract.try_cancel(root, self.who(n[1])).is_ok()
            }
            "pay" => {
                let (root, lines, _) = &self.batches[n[0] as usize];
                contract.try_pay(root, lines).is_ok()
            }
            "pass_on" => {
                let (root, lines, _) = &self.batches[n[0] as usize];
                contract
                    .try_assign(root, &lines.get_unchecked(0), self.who(11), &n[1].into())
                    .is_ok()
            }
            "promise" => {
                let (root, lines, _) = &self.batches[n[0] as usize];
                contract
                    .try_assign_waiting(root, &lines.get_unchecked(0), self.who(11), &n[1].into())
                    .is_ok()
            }
            "earn" => {
                let token = StellarAssetClient::new(env, &self.company.token.address);
                token.mint(&contract.address, &n[0].into());
                true
            }
            "lock" => {
                let (root, lines, _) = &self.batches[n[0] as usize];
                contract.try_lock(root, &lines.get_unchecked(0)).is_ok()
            }
            "offer" => {
                let (root, lines, _) = &self.batches[n[0] as usize];
                contract
                    .try_offer(root, &lines.get_unchecked(0), &n[1].into())
                    .is_ok()
            }
            "early" => {
                let (root, lines, _) = &self.batches[n[0] as usize];
                contract
                    .try_pay_early(root, &lines.get_unchecked(0), &n[1].into(), self.who(n[2]))
                    .is_ok()
            }
            "allow" => contract
                .try_allow_set_aside(&hash(n[0]), &n[1].into(), self.who(n[2]))
                .is_ok(),
            "hand_on" => {
                let keys = &self.batches[n[0] as usize].1.get_unchecked(0).keys;
                contract
                    .try_pass_on(keys, self.who(n[1]), self.who(n[2]), &n[3].into())
                    .is_ok()
            }
            "pay_part" => {
                let keys = &self.batches[n[0] as usize].1.get_unchecked(0).keys;
                contract.try_pay_part(keys, self.who(n[1])).is_ok()
            }
            "repeat" => contract
                .try_approve_repeat(
                    &hash(n[0]),
                    &(n[1] as u32),
                    &n[2].into(),
                    &hash(n[3]),
                    self.who(n[4]),
                )
                .is_ok(),
            "pause" => contract.try_pause(self.who(n[0])).is_ok(),
            "resume" => contract.try_resume(self.who(n[0])).is_ok(),
            _ => unreachable!("{name} is no step"),
        }
    }
}

#[test]
fn the_practice_ledger_gives_the_same_answers() {
    let mut story = Story::new(0);
    let mut steps = 0;
    for (at, told) in TOLD.lines().enumerate() {
        let at = at + 1;
        let words: StdVec<&str> = told.split(' ').collect();
        let numbers =
            |of: &[&str]| -> StdVec<i64> { of.iter().map(|word| word.parse().unwrap()).collect() };
        match words[0] {
            "company" => story = Story::new(numbers(&words[1..])[0]),
            "line" => story.add_line(words[1], &numbers(&words[2..])),
            "batch" => story.add_batch(numbers(&words[1..])[0]),
            "owner" => {
                let n = numbers(&words[1..]);
                let has = story.company.balance(story.who(n[0]));
                assert_eq!(has as i64, n[1], "line {at}: {told}");
            }
            "aside" => {
                let aside = story.company.contract.all_set_aside();
                assert_eq!(aside as i64, numbers(&words[1..])[0], "line {at}: {told}");
            }
            "paid" => {
                let n = numbers(&words[1..]);
                let paid = story.company.contract.paid(&story.company.hash(n[0] as u8));
                let paid = [
                    paid.total as i64,
                    paid.count.into(),
                    paid.last_seq.into(),
                    paid.joined.into(),
                ];
                assert_eq!(paid, n[1..], "line {at}: {told}");
            }
            name => {
                let [given @ .., answer, left] = &words[1..] else {
                    unreachable!("{told}")
                };
                let accepted = story.does(name, &numbers(given));
                assert_eq!(accepted, *answer == "+", "line {at}: {told}");
                let now = story.company.contract.left_for_one();
                assert_eq!(now, left.parse::<i128>().unwrap(), "line {at}: {told}");
                steps += 1;
            }
        }
    }
    assert!(steps > 2900, "only {steps} steps");
}
