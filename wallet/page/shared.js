export const $ = (id) => document.getElementById(id);

/** Calls our own server. With a body it is a POST. */
export async function api(path, body) {
  const reply = await fetch(`/api${path}`, body && {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  const data = await reply.json();
  if (!reply.ok) throw new Error(data.error ?? "The server refused this.");
  return data;
}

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
