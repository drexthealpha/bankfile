#!/bin/sh
# Builds the contract and writes it, made smaller, to wasm/.
# Needs Rust with the wasm32v1-none target, and Node.js for binaryen's wasm-opt.
# Set WASM_OPT to use a wasm-opt that is already installed.
set -eu
cd "$(dirname "$0")"
target=${CARGO_TARGET_DIR:-target}
WASM_OPT=${WASM_OPT:-npx --yes --package=binaryen@132.0.0 wasm-opt}
cargo build --locked --release --target wasm32v1-none --workspace
mkdir -p wasm
for name in bankfile test_wallet; do
    $WASM_OPT --mvp-features --enable-mutable-globals -Oz --converge \
        "$target/wasm32v1-none/release/$name.wasm" -o "wasm/$name.wasm"
done
sha256sum wasm/*.wasm
