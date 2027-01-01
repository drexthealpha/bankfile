// Runs the customer's check of pages/check.js outside a browser: [transaction, wallet, what the page asked for].
"use strict";
const { pays } = require("../../pages/check.js");
try {
  pays(...JSON.parse(require("fs").readFileSync(0, "utf8")));
  console.log("ok");
} catch (error) {
  console.log(error.message);
}
