// Runs static/check.js outside a browser. Reads {request, purpose, me, known, chain} from standard input.
"use strict";
const { check, hex } = require("../bankfile/static/check.js");
const { scValToNative } = require("../bankfile/static/stellar-sdk-17.5.0.min.js");
const input = JSON.parse(require("fs").readFileSync(0, "utf8"));
const { chain } = input; // what the contract would answer: {approvers, token, payees: {hash: address}}
const ask = chain && (async (name, hash) => name === "config" ? chain : chain.payees[hex(scValToNative(hash))]);
check({ ...input, ask }).then((r) => ({ ok: r }), (e) => ({ refused: e.message })).then((r) => console.log(JSON.stringify(r)));
