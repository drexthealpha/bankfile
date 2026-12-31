// Behind the link that a company gets from who pays it with a bill: make a wallet here, and see the money that comes to it.
import { KeyRoundIcon, WalletIcon } from "lucide-react"
import { useState } from "react"
import { Address, Do, Notice, Task, Title, useServer, Waiting } from "@/components/parts"
import { Button } from "@/components/ui/button"
import { acceptAt, KeepKey } from "@/components/wallet"
import { keep, newSecret, publicOf, walletAddress } from "@/lib/keys"
import type { About, WalletAnswer } from "@/lib/answers"
import Part from "@/pages/part"

export default function Wallet({ link, about }: { link: string; about: About }) {
  const [token, code] = link.split("."),
    [found, again] = useServer<WalletAnswer>(`wallet/${token}`, 20),
    [made, make] = useState("") // the key of a new wallet
  if (!found || found.failed) return <Waiting data={found} />
  if (found.address) {
    const ready = (
      <Notice kind="good" title="Your wallet is ready">
        The company that sent you this link has your address now: <Address>{found.address}</Address>. Keep this link. It shows the money
        that is there for you.
      </Notice>
    )
    return found.key ? <Part bill={found.key} to={found.address} about={about} none={ready} /> : ready
  }
  const accept = async (address: string, secret = "") => {
    await acceptAt(token, code, found.contract, address, secret)
    if (secret) keep(`wallet ${address}`, { own: secret }) // so that you can pay on from this page
    await again()
  }
  if (made) return <KeepKey secret={made} label="I kept it. Pay me here" then={() => accept(publicOf(made), made)} />
  return (
    <>
      <Title icon={WalletIcon}>You can be paid with a bill of {found.company}</Title>
      <Task
        icon={KeyRoundIcon}
        title="Get paid without a wallet app"
        text="This page makes a wallet with a key that you write down. It works in every browser, with nothing to install, and costs you nothing."
        action={
          <Button onClick={() => make(newSecret())}>
            <KeyRoundIcon />
            Make a wallet with a key
          </Button>
        }
      />
      {!about.practice && (
        <Task
          icon={WalletIcon}
          title="Use a Stellar wallet you have"
          text="Varial, which was called Freighter. It asks you once, to accept the money. Never type a secret key or recovery words here."
          action={
            <Do variant="outline" icon={WalletIcon} busy="Look at your wallet" act={async () => accept(await walletAddress())}>
              Use my wallet
            </Do>
          }
        />
      )}
    </>
  )
}
