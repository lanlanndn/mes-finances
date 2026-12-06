/* Petit magasin clé/valeur IndexedDB, partagé entre la page et le service worker. */
const IDB = (() => {
  let ouverture;
  function base() {
    ouverture ??= new Promise((ok, ko) => {
      const r = indexedDB.open("finances-mobile", 1);
      r.onupgradeneeded = () => r.result.createObjectStore("kv");
      r.onsuccess = () => ok(r.result);
      r.onerror = () => ko(r.error);
    });
    return ouverture;
  }
  async function tx(mode, fn) {
    const db = await base();
    return new Promise((ok, ko) => {
      const t = db.transaction("kv", mode);
      const req = fn(t.objectStore("kv"));
      t.oncomplete = () => ok(req && req.result);
      t.onerror = () => ko(t.error);
    });
  }
  return {
    get: (k) => tx("readonly", (s) => s.get(k)),
    set: (k, v) => tx("readwrite", (s) => s.put(v, k)),
    del: (k) => tx("readwrite", (s) => s.delete(k)),
  };
})();

/* File d'attente : [{type: "ajout", uid, data} | {type: "suppr", uid}] envoyée dans l'ordre. */
let envoiEnCours = null;
async function synchroniser() {
  envoiEnCours ??= (async () => {
    const jeton = await IDB.get("jeton");
    if (!jeton) return { ok: false, raison: "non_associe" };
    let file = (await IDB.get("file")) || [];
    const retours = [];
    while (file.length) {
      const it = file[0];
      let r;
      try {
        r = await fetch(it.type === "ajout" ? "/api/mobile/depense" : "/api/mobile/supprimer", {
          method: "POST",
          headers: { "Content-Type": "application/json", "X-Finances": "1", Authorization: "Bearer " + jeton },
          body: JSON.stringify(it.type === "ajout" ? { uid: it.uid, ...it.data } : { uid: it.uid }),
        });
      } catch {
        return { ok: false, raison: "injoignable", restant: file.length, retours };
      }
      if (r.status === 401) return { ok: false, raison: "non_associe", restant: file.length, retours };
      if (r.status >= 500 || r.status === 403 || r.status === 404 || r.status === 502 || r.status === 503) {
        return { ok: false, raison: "injoignable", restant: file.length, retours };
      }
      let j = {};
      try { j = await r.json(); } catch { /* réponse vide */ }
      retours.push({ ...it, statut: r.status, reponse: j });
      if (r.status === 400) {   // refusée par le serveur : on la garde de côté pour l'afficher
        const rejets = (await IDB.get("rejets")) || [];
        rejets.unshift({ ...it, erreur: j.erreur || "refusée", quand: new Date().toISOString() });
        await IDB.set("rejets", rejets.slice(0, 20));
      }
      file = ((await IDB.get("file")) || []).filter((x) => !(x.uid === it.uid && x.type === it.type));
      await IDB.set("file", file);
    }
    return { ok: true, restant: 0, retours };
  })();
  try { return await envoiEnCours; } finally { envoiEnCours = null; }
}
