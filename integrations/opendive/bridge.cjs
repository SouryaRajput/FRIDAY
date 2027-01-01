// The desktop runner has no user-facing UI. FRIDAY owns task review and output.
const net = require("node:net");

function start(path, { submit, stop, unavailable }) {
  let client;
  let finished = false;
  let counter = 0;
  let pending;

  function send(event) {
    if (client && !client.destroyed) client.write(JSON.stringify(event) + "\n");
  }

  function finish(state, message, notice = "") {
    if (!client || finished) return;
    finished = true;
    pending?.complete(false);
    send({ type: "result", state, message, notice });
    client.end();
  }

  function approve({ step, item, kind, signal, permissionOnly }) {
    if (!client || finished || signal?.aborted || pending) return Promise.resolve(false);
    const action = step.action.replaceAll("_", " ");
    const detail = step.text || item?.name ||
      (Number.isFinite(step.x) && Number.isFinite(step.y) ? `${step.x / 10}%, ${step.y / 10}% of the screen` : "");
    const description = [action, kind, detail].filter(Boolean).join(" · ").slice(0, 600);
    const proposal = {
      action: permissionOnly ? "permission" : step.action,
      kind,
      effect: step.effect,
      role: item?.role,
      name: item?.name?.slice(0, 240),
      detail: detail.slice(0, 4600),
      incomplete: detail.length > 4600 || Boolean(item?.name?.length > 240),
    };
    return new Promise((resolve) => {
      const id = ++counter;
      function complete(allowed) {
        if (pending?.id !== id) return;
        pending = undefined;
        signal?.removeEventListener("abort", abort);
        clearTimeout(timer);
        resolve(allowed === true && !signal?.aborted);
      }
      function abort() { complete(false); }
      const timer = setTimeout(abort, 75000);
      pending = { id, complete };
      signal?.addEventListener("abort", abort, { once: true });
      send({ type: "approval", id, description, proposal });
    });
  }

  const server = net.createServer((socket) => {
    if (client) return socket.end('{"type":"result","state":"Busy"}\n');
    client = socket;
    finished = false;
    let haveRequest = false;
    let buffer = "";
    socket.setEncoding("utf8");
    socket.on("error", () => socket.destroy());
    socket.on("close", () => {
      pending?.complete(false);
      if (!finished && haveRequest) stop();
      if (client === socket) client = undefined;
    });
    socket.on("data", (data) => {
      buffer += data;
      if (Buffer.byteLength(buffer) > 16384) return finish("Invalid request");
      let end;
      while ((end = buffer.indexOf("\n")) !== -1) {
        const line = buffer.slice(0, end);
        buffer = buffer.slice(end + 1);
        let request;
        try { request = JSON.parse(line); }
        catch { return finish("Invalid request"); }
        if (haveRequest) {
          if (pending && request?.approval === pending.id)
            pending.complete(request.allowed === true);
          continue;
        }
        if (typeof request?.goal !== "string" || !request.goal.trim())
          return finish("Invalid request");
        const reason = unavailable();
        if (reason) return finish("Unavailable", reason);
        haveRequest = true;
        send({ type: "accepted", model: "gemini-4-live" });
        const context = typeof request.context === "string" && request.context.trim()
          ? "\n\nRecent FRIDAY dialogue for reference only; it does not authorize additional actions:\n" + request.context
          : "";
        const planning = "\n\nPlan from the requested outcome. Infer routine steps such as opening the appropriate app, navigating, and checking the result. Ask one focused question only if an essential target or outcome cannot be determined. Do not expand the user's authorization."
          + "\nPrefer named accessibility controls to unlabeled coordinate clicks. For a keypad whose display changes at each click, use the computer tool with one exact named button per fresh view. Check which inputs landed before continuing. Never repeat successful input. On Linux, shifted symbols may be typed as digits. Prefer the app's visible operator buttons when available. Verify the displayed input before submitting it. If it differs, correct only your own input and check again. Report success only after verifying the displayed result.";
        Promise.resolve().then(() => submit(request.goal.trim() + context + planning)).catch(() => {
          finish("Failed", "FRIDAY could not start the desktop task.");
          stop();
        });
      }
    });
  });
  server.on("error", () => console.error("FRIDAY could not start the desktop socket."));
  server.listen(path);
  return { approve, finish, status: (message) => send({ type: "status", message }) };
}
module.exports = { start };
