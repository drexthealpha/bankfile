// Signing with the Stellar wallet that a person has already, through the wallet's own page library (SEP-43 and SEP-53).
"use strict";
(() => {
  const { Keypair } = StellarSdk;
  const PASSPHRASE = "Test SDF Network ; September 2015";
  const NOTHING = "Nothing was signed.";
  const bytes = (text) => Uint8Array.from(atob(text), (c) => c.charCodeAt(0));
  const digest = async (data) => new Uint8Array(await crypto.subtle.digest("SHA-256", data));

  /** The wallet's answer, or a plain sentence about why there is none. */
  const answer = async (asked) => {
    const said = await asked;
    if (said.error) throw new Error(said.error.code === -4 ? `You said no in the wallet. ${NOTHING}` : `The wallet says: ${said.error.message || said.error}. ${NOTHING}`);
    return said;
  };
  /** The wallet's address on the test network. `wanted`: the address that this person signs with. */
  const address = async (wanted) => {
    if (!(await answer(freighterApi.isConnected())).isConnected) throw new Error("No Stellar wallet was found in this browser. Install Varial, which was called Freighter, then load this page again.");
    const mine = (await answer(freighterApi.requestAccess())).address;
    if (!mine) throw new Error(`The wallet gave no address. ${NOTHING}`);
    if ((await answer(freighterApi.getNetwork())).networkPassphrase !== PASSPHRASE) throw new Error(`Set your wallet to the test network, then try again. ${NOTHING}`);
    if (wanted && mine !== wanted) throw new Error(`Your wallet shows ${mine}, but you sign with ${wanted}. Choose that account in the wallet, then try again. ${NOTHING}`);
    return mine;
  };
  /** The signature in base64, after checking that it belongs to this address and these bytes. */
  const checked = async (mine, data, signature) => {
    const raw = typeof signature === "string" ? bytes(signature) : Uint8Array.from(signature || []);
    if (raw.length !== 64 || !Keypair.fromPublicKey(mine).verify(await digest(data), raw)) throw new Error("The wallet's signature does not fit this request. Nothing was sent.");
    return btoa(String.fromCharCode(...raw));
  };
  window.BankfileWallet = {
    address,
    async sign(payload, mine) {
      await address(mine);
      const { signedAuthEntry } = await answer(freighterApi.signAuthEntry(payload, { networkPassphrase: PASSPHRASE, address: mine }));
      return checked(mine, bytes(payload), signedAuthEntry);
    },
    /** Signs a short text that the wallet shows. It proves whose address this is, and moves nothing. */
    async prove(text) {
      const mine = await address();
      const { signedMessage } = await answer(freighterApi.signMessage(text, { networkPassphrase: PASSPHRASE, address: mine }));
      return { address: mine, signature: await checked(mine, new TextEncoder().encode(`Stellar Signed Message:\n${text}`), signedMessage), wallet: true };
    },
  };
})();
