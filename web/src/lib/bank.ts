// From the supplier's wallet to its bank account, through a service that takes the coins and pays bank money (SEP-1,
// SEP-10 and SEP-24). The bank details are typed on the service's page: they never reach this page or the company.
import network from "../../../server/bankfile/ledger/network.json"
import { NETWORK } from "./keys"
import type { Bank } from "./answers"
import { StellarSdk } from "./outside"

/** What the bank service says of a payout (SEP-24). */
export type Payout = {
  status: string
  message?: string
  id: string
  amount_in: string
  amount_out: string
  amount_fee?: string
  fee_details?: { total: string }
  withdraw_anchor_account: string
  withdraw_memo: string
  withdraw_memo_type: "hash" | "text" | "id"
}

async function ask<T>(url: string, options?: RequestInit): Promise<T> {
  const reply = await fetch(url, options),
    data = await reply.json().catch(() => ({}))
  if (!reply.ok) throw new Error(data.error ?? "The bank service gave no clear answer. Try again.")
  return data
}

/** `signs`: signs a whole transaction for `address`, and gives it back. */
export async function toBank(service: Bank, address: string, amount: string, signs: (xdr: string) => Promise<string>) {
  const file = await (await fetch(`https://${service.name}/.well-known/stellar.toml`)).text()
  const line = (key: string) => {
    const found = file.match(new RegExp(`^${key}\\s*=\\s*"([^"]+)"`, "m"))?.[1]
    if (!found) throw new Error(`${service.name} does not pay out from this kind of wallet.`)
    return found
  }
  const login = line("WEB_AUTH_ENDPOINT"),
    pay = line("TRANSFER_SERVER_SEP0024"),
    asked = await ask<{ transaction: string }>(`${login}?account=${address}&home_domain=${service.name}`)
  // Refuses everything that is not a login: a transaction with a number that no account can send.
  const { clientAccountID } = StellarSdk.WebAuth.readChallengeTx(
    asked.transaction,
    line("SIGNING_KEY"),
    NETWORK,
    service.name,
    new URL(login).host,
  )
  if (clientAccountID !== address) throw new Error("The bank service asked for somebody else's login. Nothing was signed.")
  const send = (body: object, more = {}) => ({
    method: "POST",
    headers: { "Content-Type": "application/json", ...more },
    body: JSON.stringify(body),
  })
  const { token } = await ask<{ token: string }>(login, send({ transaction: await signs(asked.transaction) })),
    mine = { Authorization: `Bearer ${token}` }
  const { id, url } = await ask<{ id: string; url: string }>(
    `${pay}/transactions/withdraw/interactive`,
    send({ asset_code: service.coin, account: address, amount, lang: "en" }, mine),
  )
  const until = async (...states: string[]) => {
    for (;;) {
      const { transaction: now } = await ask<{ transaction: Payout }>(`${pay}/transaction?id=${id}`, { headers: mine })
      if (states.includes(now.status)) return now
      if (/^(error|expired|refunded|no_market|too_)/.test(now.status))
        throw new Error(`The bank service stopped: ${now.message ?? now.status}.`)
      await new Promise((next) => setTimeout(next, 3000))
    }
  }
  return {
    /** The service's page for the bank details. */
    page: url,
    /** Waits for them. Says what the service takes, what arrives and what it costs. */
    details: () => until("pending_user_transfer_start"),
    /** Sends the money, with the number that the service gave, and waits until it paid the bank. */
    confirm: async (offer: Payout) => {
      const { Asset, Memo, Operation, TransactionBuilder, rpc } = StellarSdk,
        server = new rpc.Server(network.rpc)
      const kind = offer.withdraw_memo_type,
        memo =
          kind === "hash" ? Memo.hash(Uint8Array.from(atob(offer.withdraw_memo), (c) => c.charCodeAt(0))) : Memo[kind](offer.withdraw_memo)
      const sent = new TransactionBuilder(await server.getAccount(address), { fee: "10000", networkPassphrase: NETWORK })
        .addOperation(
          Operation.payment({
            destination: offer.withdraw_anchor_account,
            asset: new Asset(service.coin, service.issuer),
            amount: offer.amount_in,
          }),
        )
        .addMemo(memo)
        .setTimeout(120)
        .build()
      const { hash } = await server.sendTransaction(TransactionBuilder.fromXDR(await signs(sent.toXDR()), NETWORK))
      if ((await server.pollTransaction(hash, { attempts: 40 })).status !== "SUCCESS")
        throw new Error("The money did not leave your wallet. Is there enough in it?")
      return until("completed", "pending_external")
    },
  }
}
