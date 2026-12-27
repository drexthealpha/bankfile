#!/bin/sh
# Builds the contract and writes it, made smaller, to wasm/.
# Needs Rust with the wasm32v1-none target, and the Stellar command line tool 30.0.1: https://developers.stellar.org/docs/tools/cli
# Another version of either gives a file with another SHA-256.
set -eu
cd "$(dirname "$0")"
stellar --version | head -n 1 | grep -q "^stellar 30\.0\.1" || { echo "This needs stellar-cli 30.0.1 (stellar --version)."; exit 1; }
for package in bankfile test-wallet; do
    stellar contract build --locked --package "$package" --out-dir wasm
done
sha256sum wasm/*.wasm
