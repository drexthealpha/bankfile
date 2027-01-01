// A customer pays with its own wallet: its invoice, and in the same transaction the bills that the company approved.
import network from "../../../server/bankfile/ledger/network.json"
import type { PayAnswer } from "./answers"
import { NETWORK, walletAddress, walletSignsTransaction } from "./keys"
import { BankfileCheck, StellarSdk } from "./outside"
import { api } from "./server"

export async function payNow(asked: PayAnswer) {
  const wallet = await walletAddress(),
    { transaction, bills } = await api<{ transaction: string; bills: number }>("pay", { ...asked, wallet })
  BankfileCheck.pays(transaction, wallet, asked)
  const signed = StellarSdk.TransactionBuilder.fromXDR(await walletSignsTransaction(transaction, wallet), NETWORK),
    server = new StellarSdk.rpc.Server(network.rpc),
    { hash } = await server.sendTransaction(signed)
  if ((await server.pollTransaction(hash, { attempts: 40 })).status !== "SUCCESS")
    throw new Error("The payment did not go through, and nothing left your wallet. Press again: a bill may have been paid meanwhile.")
  return { tx: hash, bills }
}
