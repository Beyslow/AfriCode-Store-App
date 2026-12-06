// app/static/js/outbox.js
//
// The outbox: sales made without a connection wait here, on the phone, until they can be sent.
// Every sale has its own id (local_id), so sending one twice can never record it twice.

(() => {
  const DB_NAME = "africode-outbox";
  const STORE = "sales";
  const SEND_TIMEOUT_MS = 8000;          // on a weak connection, stop waiting after 8 seconds and keep the sale safe
  const IN_FLIGHT_MS = 60000;            // a sale being sent right now isn't touched by the background sync

  function openDb() {
    return new Promise((resolve, reject) => {
      const request = indexedDB.open(DB_NAME, 1);
      request.onupgradeneeded = () => request.result.createObjectStore(STORE, { keyPath: "local_id" });
      request.onsuccess = () => resolve(request.result);
      request.onerror = () => reject(request.error);
    });
  }

  // Run one action on the store, and wait until the browser has really finished saving it
  async function run(mode, action) {
    const db = await openDb();
    return new Promise((resolve, reject) => {
      const tx = db.transaction(STORE, mode);
      const request = action(tx.objectStore(STORE));
      tx.oncomplete = () => { db.close(); resolve(request.result); };
      tx.onerror = () => { db.close(); reject(tx.error); };
      tx.onabort = () => { db.close(); reject(tx.error); };
    });
  }

  const notify = () => window.dispatchEvent(new CustomEvent("outbox:update"));

  const add = async (sale) => { const r = await run("readwrite", (s) => s.put(sale)); notify(); return r; };        // put: adds, or replaces the same id
  const remove = async (id) => { const r = await run("readwrite", (s) => s.delete(id)); notify(); return r; };
  const all = () => run("readonly",  (store) => store.getAll());

  // Send one sale to the server. Never throws: it always says what happened.
  async function send(sale) {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), SEND_TIMEOUT_MS);
    try {
      const response = await fetch("/sales/sync", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(sale),
        signal: controller.signal,
        credentials: "same-origin",
      });
      const body = await response.json().catch(() => ({}));
      return { reached: true, status: response.status, ...body };
    } catch (error) {
      return { reached: false };                       // no connection, or too slow
    } finally {
      clearTimeout(timer);
    }
  }

    // Send everything this person has waiting. Safe to call as often as you like.
  let syncing = false;
  async function sync() {
    if (syncing || !navigator.onLine || !window.APP) return 0;
    syncing = true;
    notify();                                          // new: the badge can show "Syncing…"
    let sent = 0;

    try {
      // Only sales from THIS business and THIS person: the server records whoever is signed in
      const mine = (await all()).filter((sale) =>
        !sale.error &&
        String(sale.business_id) === String(window.APP.business) &&
        String(sale.user_id) === String(window.APP.user) &&
        (!sale.strict || Date.now() - Date.parse(sale.created_at) > IN_FLIGHT_MS)
      );
      mine.sort((a, b) => a.created_at.localeCompare(b.created_at));     // oldest first

      for (const sale of mine) {
        const result = await send({ ...sale, strict: false });
        if (result.reached && result.ok) {
          await remove(sale.local_id);                 // the server has it (or already had it)
          sent++;
        } else if (result.reached && result.status === 400) {
          // The server says this sale can never be valid: keep it, but stop retrying it
          await add({ ...sale, error: result.error || "The server could not accept this sale." });
        } else {
          break;                                       // no connection, signed out, or a server problem: try again later
        }
      }
    } catch (error) {
      // the phone's storage isn't available: nothing to send
    } finally {
      syncing = false;
      notify();                                        // new: the badge re-counts
    }

    if (sent > 0) window.dispatchEvent(new CustomEvent("outbox:changed", { detail: { sent } }));
    return sent;
  }

  window.Outbox = { add, remove, all, send, sync, isSyncing: () => syncing };
})();