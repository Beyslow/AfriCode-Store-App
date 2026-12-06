(() => {
  const el = document.getElementById("sync-status");
  if (!el || !window.Outbox) return;

  let doneUntil = 0;                       // show "All synced" until this time

  function show(text, state) {
    el.textContent = text;
    el.className = "sync-status " + state;
    el.hidden = false;
  }

  async function update() {
    if (!window.APP) { el.hidden = true; return; }

    let sales = [];
    try { sales = await Outbox.all(); } catch (e) { return; }

    // Same filter sync() uses, so the count only includes sales this phone will actually send
    const mine = sales.filter((s) =>
      String(s.business_id) === String(window.APP.business) &&
      String(s.user_id) === String(window.APP.user));
    const waiting = mine.filter((s) => !s.error).length;
    const stuck = mine.length - waiting;

    if (waiting > 0 && Outbox.isSyncing()) show("Syncing…", "syncing");
    else if (waiting > 0) show(waiting + " waiting to sync" + (navigator.onLine ? "" : " · offline"), "pending");
    else if (stuck > 0) show(stuck + " couldn't be sent", "error");
    else if (Date.now() < doneUntil) show("All synced ✓", "done");
    else el.hidden = true;
  }

  window.addEventListener("outbox:update", update);
  window.addEventListener("outbox:changed", (e) => {
    if (e.detail && e.detail.sent) {
      doneUntil = Date.now() + 3000;       // keep the green badge for 3 seconds
      setTimeout(update, 3100);            // then hide it
    }
    update();
  });
  window.addEventListener("online", update);
  window.addEventListener("offline", update);
  update();
})();