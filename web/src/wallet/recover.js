// Opens a wallet with a backup, without the company's server. Also opens it
// with a passkey that a backup added, which the wallet library itself will not
// do in a fresh browser. It signs only the two calls built in this file.
import {
  Account,
  Address,
  Keypair,
  Networks,
  Operation,
  StrKey,
  TransactionBuilder,
  nativeToScVal,
  rpc,
  scValToNative,
  xdr,
} from "@stellar/stellar-sdk"
import {
  KNOWN_AUTH_DIGEST_SCHEMES,
  buildI128ScVal,
  computeEntryAuthDigest,
  createDelegatedSigner,
  createEd25519Signer,
  createWebAuthnSigner,
  readTokenDecimals,
  signerToScVal,
  tokenAmountToRawUnits,
} from "smart-account-kit"
import { startAuthentication, startRegistration } from "@simplewebauthn/browser"
import { $, send as tell, whileBusy } from "./shared.js"

const text = $("settings").textContent
const settings = {
  rpc: "https://soroban-testnet.stellar.org",
  key_verifier: "CAAVTMCBXEIBPR64EAASKFXERVPYFZA2JYP5A3BG6PESWEFUJX5IHKN4",
  verifier: "CC7EKIHQP3TN4CARQDND6CEOY2UXLWWC2X5GHTD5NLAT7BG5GPZIOM3F",
  ...(text.startsWith("{/*") ? {} : JSON.parse(text)),
}
settings.server ??= new URLSearchParams(location.search).get("server") // the company's, which pays the fee for a passkey
const passphrase = Networks.TESTNET
const server = new rpc.Server(settings.rpc)
const READER = "GAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAWHF" // reads need no real account
const SIGN_LEDGERS = 120 // about 10 minutes
const MAX_RULES = 15
const NO_SUCH_RULE = "#3000"
const sites = window.isSecureContext && location.protocol.startsWith("http")

let wallet, token, decimals, signer, rule, scheme

// ---- Reading the chain ----

const reader = () => new Account(READER, "0")

function transaction(source, func, auth, seconds = 600) {
  return new TransactionBuilder(source, { fee: "10000", networkPassphrase: passphrase })
    .addOperation(Operation.invokeHostFunction({ func, auth }))
    .setTimeout(seconds)
    .build()
}

const invoke = (contract, name, ...args) =>
  xdr.HostFunction.hostFunctionTypeInvokeContract(
    new xdr.InvokeContractArgs({ contractAddress: new Address(contract).toScAddress(), functionName: name, args }),
  )

/** Tries a dry run again when the public server is busy. */
async function simulate(tx) {
  let reply
  for (const wait of [1, 3, 6, 12, 0]) {
    try {
      reply = await server.simulateTransaction(tx)
      break
    } catch (error) {
      if (!wait) throw new Error("The Stellar server is busy. Try again in a minute.")
      await new Promise((done) => setTimeout(done, wait * 1000))
    }
  }
  if (rpc.Api.isSimulationError(reply)) {
    const codes = [...new Set(reply.error.match(/Error\([A-Za-z]+, [#\w]+\)/g) ?? [reply.error.slice(0, 200)])]
    throw new Error(`The network refused it: ${codes.join(", ")}`)
  }
  return reply
}

const read = async (contract, name, ...args) => (await simulate(transaction(reader(), invoke(contract, name, ...args), []))).result.retval

/** The rule that lets this one signer act alone, or null. */
async function findRule(wanted) {
  const count = Number(scValToNative(await read(wallet, "get_context_rules_count")))
  for (let id = 0; id < Math.min(count, MAX_RULES); id++) {
    const found = await read(wallet, "get_context_rule", nativeToScVal(id, { type: "u32" })).catch((error) => {
      if (error.message.includes(NO_SUCH_RULE)) return null // removed
      throw error
    })
    if (!found) continue
    const field = Object.fromEntries(found.map.map((e) => [e.key.sym.toString(), e.val]))
    const alone =
      field.signers.vec.length === 1 &&
      scValToNative(field.policies).length === 0 &&
      field.valid_until.type === "scvVoid" &&
      scValToNative(field.context_type)[0] === "Default"
    if (alone && wanted(field.signers.vec[0])) return { id, signer: field.signers.vec[0] }
  }
  return null
}

// ---- The three kinds of signer ----

const same = (a, b) => a.toXdr("base64") === b.toXdr("base64")

function keySigner(secret) {
  let pair
  try {
    pair = Keypair.fromSecret(secret)
  } catch {
    throw new Error("That is not a recovery key.")
  }
  const value = signerToScVal(createEd25519Signer(settings.key_verifier, pair.rawPublicKey()))
  return { kind: "key", payer: pair.publicKey(), pair, matches: (s) => same(s, value), sign: (digest) => pair.sign(digest) }
}

function addressSigner(address) {
  if (!StrKey.isValidEd25519PublicKey(address)) throw new Error("That is not a Stellar address.")
  const value = signerToScVal(createDelegatedSigner(address))
  return { kind: "address", payer: address, matches: (s) => same(s, value), sign: () => new Uint8Array() }
}

const toBytes = (s) => Uint8Array.from(atob(s.replace(/-/g, "+").replace(/_/g, "/")), (c) => c.charCodeAt(0))
const toText = (b) =>
  btoa(String.fromCharCode(...b))
    .replace(/\+/g, "-")
    .replace(/\//g, "_")
    .replace(/=/g, "")

/** r and s as 64 bytes, with the low s the network insists on. */
function plainSignature(der) {
  const ORDER = 0xffffffff00000000ffffffffffffffffbce6faada7179e84f3b9cac2fc632551n
  const number = (at) =>
    BigInt("0x" + Array.from(der.subarray(at + 2, at + 2 + der[at + 1]), (b) => b.toString(16).padStart(2, "0")).join(""))
  const r = number(2),
    s = number(4 + der[3])
  const hex = [r, s > ORDER / 2n ? ORDER - s : s].map((n) => n.toString(16).padStart(64, "0")).join("")
  return Uint8Array.from(hex.match(/../g), (h) => parseInt(h, 16))
}

function passkeySigner() {
  const passkey = async (challenge, id) =>
    startAuthentication({
      optionsJSON: {
        challenge: toText(challenge),
        rpId: location.hostname,
        userVerification: "required",
        allowCredentials: id ? [{ id, type: "public-key" }] : [],
      },
    })
  let id
  return {
    kind: "passkey",
    async choose() {
      ;({ id } = await passkey(crypto.getRandomValues(new Uint8Array(32))))
    },
    matches(value) {
      const [kind, verifier, data] = scValToNative(value)
      return kind === "External" && verifier === settings.verifier && toText(data.subarray(65)) === id
    },
    async sign(digest) {
      const { response } = await passkey(digest, id)
      const bytes = (key, value) => new xdr.ScMapEntry({ key: xdr.ScVal.scvSymbol(key), val: xdr.ScVal.scvBytes(value) })
      return xdr.ScVal.scvMap([
        bytes("authenticator_data", toBytes(response.authenticatorData)),
        bytes("client_data", toBytes(response.clientDataJSON)),
        bytes("signature", plainSignature(toBytes(response.signature))),
      ]).toXdr()
    },
  }
}

// ---- Signing and sending ----

/** Signs the wallet's one authorization entry with the backup. */
async function authorize(func) {
  const asked = await simulate(transaction(reader(), func, []))
  const entry = asked.result.auth.find((e) => {
    const c = e.credentials.address ?? e.credentials.addressV2
    return c && Address.fromScAddress(c.address).toString() === wallet
  })
  if (!entry || asked.result.auth.length !== 1) throw new Error("The network asked for an unexpected signature.")
  const until = asked.latestLedger + SIGN_LEDGERS
  const { authDigest, delegatedAuthArgs } = computeEntryAuthDigest(passphrase, entry, until, [rule.id], scheme)
  const signature = await signer.sign(authDigest)
  const v2 = !entry.credentials.address
  const old = entry.credentials.address ?? entry.credentials.addressV2
  const credentials = new xdr.SorobanAddressCredentials({
    address: old.address,
    nonce: old.nonce,
    signatureExpirationLedger: until,
    signature: xdr.ScVal.scvMap([
      new xdr.ScMapEntry({ key: xdr.ScVal.scvSymbol("context_rule_ids"), val: xdr.ScVal.scvVec([xdr.ScVal.scvU32(rule.id)]) }),
      new xdr.ScMapEntry({
        key: xdr.ScVal.scvSymbol("signers"),
        val: xdr.ScVal.scvMap([new xdr.ScMapEntry({ key: rule.signer, val: xdr.ScVal.scvBytes(signature) })]),
      }),
    ]),
  })
  const auth = [
    new xdr.SorobanAuthorizationEntry({
      credentials: v2
        ? xdr.SorobanCredentials.sorobanCredentialsAddressV2(credentials)
        : xdr.SorobanCredentials.sorobanCredentialsAddress(credentials),
      rootInvocation: entry.rootInvocation,
    }),
  ]
  if (signer.kind === "address") {
    // The backup wallet pays the fee, so its ordinary transaction signature
    // also counts as its yes to the wallet's question.
    auth.push(
      new xdr.SorobanAuthorizationEntry({
        credentials: xdr.SorobanCredentials.sorobanCredentialsSourceAccount(),
        rootInvocation: new xdr.SorobanAuthorizedInvocation({
          function: xdr.SorobanAuthorizedFunction.sorobanAuthorizedFunctionTypeContractFn(
            new xdr.InvokeContractArgs({
              contractAddress: new Address(wallet).toScAddress(),
              functionName: "__check_auth",
              args: delegatedAuthArgs,
            }),
          ),
          subInvocations: [],
        }),
      }),
    )
  }
  return auth
}

async function send(tx) {
  const sent = await server.sendTransaction(tx)
  if (sent.status === "ERROR") throw new Error("The network did not take it. Check the fee account.")
  const done = await server.pollTransaction(sent.hash, { attempts: 40 })
  if (done.status !== "SUCCESS") throw new Error(`The network refused it: ${sent.hash}`)
  return sent.hash
}

async function act(func) {
  const auth = await authorize(func)
  if (signer.kind === "passkey") {
    const { hash } = await tell(settings.server, "wallet/relay", { func: func.toXdr("base64"), auth: auth.map((e) => e.toXdr("base64")) })
    return `Done. Receipt: ${hash}`
  }
  const source = await server.getAccount(signer.payer).catch(() => {
    throw new Error("The fee account has no lumens yet.")
  })
  const tx = transaction(source, func, auth)
  const ready = rpc.assembleTransaction(tx, await simulate(tx)).build()
  if (signer.kind === "key") {
    ready.sign(signer.pair)
    return `Done. Receipt: ${await send(ready)}`
  }
  $("unsigned").value = ready.toXdr()
  $("outside").hidden = false
  return "Now sign in your Stellar wallet."
}

// ---- The page ----

async function refresh() {
  const units = scValToNative(await read(token, "balance", new Address(wallet).toScVal()))
  const digits = units.toString().padStart(decimals + 1, "0")
  $("balance").textContent = $("amount").value = `${digits.slice(0, -decimals)}.${digits.slice(-decimals)}`.replace(/\.?0+$/, "")
  if (signer.kind === "passkey") {
    $("fees").textContent = "The company's server pays the network fee."
    return
  }
  const funded = await server.getAccount(signer.payer).then(
    () => true,
    () => false,
  )
  $("fees").textContent = `The network fee is paid by ${signer.payer}. ${funded ? "" : "It has no lumens yet."}`
  $("friendbot").hidden = funded
}

document.querySelectorAll("[name=kind]").forEach(
  (radio) =>
    (radio.onchange = () => {
      $("for-key").hidden = radio.value !== "key"
      $("for-address").hidden = radio.value !== "address"
      $("actions").hidden = true
    }),
)

const on = (id, work, after = refresh) => {
  $(id).onclick = whileBusy(work, after)
}

on("check", async () => {
  $("actions").hidden = $("outside").hidden = true
  wallet = $("wallet").value.trim()
  token = $("token").value.trim()
  if (!StrKey.isValidContract(wallet) || !StrKey.isValidContract(token)) throw new Error("Check the wallet and token.")
  const code = (
    await server.getContractData(wallet, xdr.ScVal.scvLedgerKeyContractInstance())
  ).val.contractData.val.instance.executable.wasmHash?.toBytes()
  scheme = KNOWN_AUTH_DIGEST_SCHEMES[Array.from(code ?? [], (b) => b.toString(16).padStart(2, "0")).join("")]
  if (!scheme) throw new Error("This is not a wallet this page knows.")
  const kind = document.querySelector("[name=kind]:checked").value
  signer =
    kind === "key" ? keySigner($("key").value.trim()) : kind === "address" ? addressSigner($("address").value.trim()) : passkeySigner()
  await signer.choose?.()
  rule = await findRule(signer.matches)
  if (!rule) throw new Error("This cannot open that wallet.")
  decimals = await readTokenDecimals({ rpc: server, networkPassphrase: passphrase, timeoutInSeconds: 30 }, token)
  $("passkey-note").textContent = sites
    ? `It will work only at ${location.hostname}.`
    : "A saved file cannot do this. Open this page at the company's website first."
  $("add-passkey").disabled = !sites
  $("actions").hidden = false
})

on("friendbot", async () => {
  const reply = await fetch(`https://friendbot.stellar.org/?addr=${signer.payer}`)
  if (!reply.ok) throw new Error("No test lumens right now. Try again.")
})

on("move", () =>
  act(
    invoke(
      token,
      "transfer",
      new Address(wallet).toScVal(),
      new Address($("to").value.trim()).toScVal(),
      buildI128ScVal(tokenAmountToRawUnits(Number($("amount").value), decimals)),
    ),
  ),
)

on("add-passkey", async () => {
  if (!sites) throw new Error("Open this page at the company's website first.")
  const made = await startRegistration({
    optionsJSON: {
      challenge: toText(crypto.getRandomValues(new Uint8Array(32))),
      rp: { id: location.hostname, name: settings.company ?? "Wallet" },
      user: { id: toText(crypto.getRandomValues(new Uint8Array(16))), name: "Recovered wallet", displayName: "Recovered wallet" },
      pubKeyCredParams: [{ alg: -7, type: "public-key" }],
      authenticatorSelection: { residentKey: "required", userVerification: "required" },
    },
  })
  const publicKey = toBytes(made.response.publicKey).slice(-65) // the raw key ends the standard wrapper
  return act(
    invoke(
      wallet,
      "add_context_rule",
      xdr.ScVal.scvVec([xdr.ScVal.scvSymbol("Default")]),
      nativeToScVal("passkey", { type: "string" }),
      xdr.ScVal.scvVoid(),
      xdr.ScVal.scvVec([signerToScVal(createWebAuthnSigner(settings.verifier, publicKey, made.id))]),
      xdr.ScVal.scvMap([]),
    ),
  )
})

on("send-signed", async () => {
  const tx = TransactionBuilder.fromXdr($("signed").value.trim(), passphrase)
  if (!tx.signatures.length) throw new Error("That text is not signed.")
  const receipt = await send(tx)
  $("outside").hidden = true
  return `Done. Receipt: ${receipt}`
})

if (settings.token) $("token").value = settings.token
document.body.dataset.ready = "yes"
