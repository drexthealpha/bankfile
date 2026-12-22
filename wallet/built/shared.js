export const $ = (id) => document.getElementById(id);

/** Asks our own server. With a body it is a POST. */
export async function send(path, body) {
  const reply = await fetch(path, body && {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  const data = await reply.json().catch(() => ({}));
  if (!reply.ok) throw new Error(data.problem ?? "The server gave no clear answer. Load the page again.");
  return data;
}

export const api = (path, body) => send(`/wallet/api${path}`, body);

/** Runs `work` with the buttons off, then `after`, and reports the outcome. */
export function whileBusy(work, after) {
  return async () => {
    const buttons = document.querySelectorAll("button");
    buttons.forEach((b) => (b.disabled = true));
    $("status").textContent = "Working. This takes a few seconds.";
    try {
      const message = (await work()) ?? "";
      await after?.();
      $("status").textContent = message;
    } catch (error) {
      $("status").textContent = `Stopped: ${error.message}`;
    } finally {
      buttons.forEach((b) => (b.disabled = false));
    }
  };
}
