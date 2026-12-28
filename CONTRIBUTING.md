# Contributing

Thank you. Small, clear changes are the easiest to accept.

1. Run `./start.sh` once, so you know what the program does. Then read [docs/how-it-works.md](docs/how-it-works.md) and [docs/for-developers.md](docs/for-developers.md).
2. For a bigger change, open an issue first and say which problem it solves.
3. Write a test that fails without your change. For a payment rule, add two: one payment that is allowed and one that is refused.
4. Run `./start.sh test` and `python3 docs/check_claims.py`. Format Python with `ruff format`, and the pages with `npx prettier@3.3.3 --write src` in `web/`. If you touched the contract, also `cargo test` and `./build.sh` in `contract/`.
5. If you changed what the program does, change the text that describes it in the same pull request.

## Rules that do not bend

- The contract decides whether money moves. A check that exists only in the server is a help for people, not protection.
- When a file or a line is unclear, hold it for a person. Never guess an amount, a supplier or an invoice number.
- Money is whole numbers or text, never floating point.
- No keys, passwords or real bank files, not even in tests. Use made-up names, or public samples whose licence allows it, and name the source.
- Do not name other companies' products in the code or the texts, unless a licence, a source or a download requires it.
- Plain words. If a 15-year-old would not understand a sentence in the README, rewrite it.

A new package needs a reason, a fixed version and a licence that fits; add it to [THIRD-PARTY.md](THIRD-PARTY.md).

By sending a change you agree that it is published under [Apache-2.0](LICENSE).
Security problems: see [SECURITY.md](SECURITY.md).
