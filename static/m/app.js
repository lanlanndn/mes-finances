/* Saisie mobile : tout est gardé dans le téléphone, puis envoyé au PC dès qu'il répond. */
"use strict";
const $ = (s) => document.querySelector(s);
const fmt = new Intl.NumberFormat("fr-FR", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const eur = (v) => fmt.format(v) + " €";
const MOIS = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre", "novembre", "décembre"];
const MOYENS = { carte: "Carte", virement: "Virement", especes: "Espèces" };
const COMPTE_MOYEN = { "Carte": "carte", "Compte courant": "virement", "Espèces / autre": "especes" };
const NB_CATS = 8;

function h(tag, attrs = {}, ...enfants) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k === "class") el.className = v;
    else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else el.setAttribute(k, v === true ? "" : v);
  }
  for (const e of enfants.flat()) if (e !== null && e !== undefined && e !== false)
    el.append(e instanceof Node ? e : document.createTextNode(String(e)));
  return el;
}
const aujourdhui = () => { const d = new Date(); d.setMinutes(d.getMinutes() - d.getTimezoneOffset()); return d.toISOString().slice(0, 10); };
const fmtJour = new Intl.DateTimeFormat("fr-FR", { day: "numeric", month: "short" });
const dateCourte = (d) => fmtJour.format(new Date(d + "T12:00:00"));
const uid = () => (crypto.randomUUID ? crypto.randomUUID() : Date.now().toString(36) + Math.random().toString(36).slice(2, 12));
let toastT;
function toast(t) { const el = $("#toast"); el.textContent = t; el.hidden = false; clearTimeout(toastT); toastT = setTimeout(() => (el.hidden = true), 3500); }

let etat = { categories: [], saisies: [], mois: null };
let toutesCats = false;
let derniereCat = null;        // dernière catégorie choisie, par sens : {depense, rembours}
let sens = "depense";          // « depense » ou « rembours » (argent reçu)
const LIBELLES = {
  depense: { lib: "Où ? (facultatif : boulangerie, Lidl…)", carte: "Carte", vir: "Virement / Wero" },
  rembours: { lib: "Qui ? (facultatif : Paul, Vinted, mutuelle…)", carte: "Sur la carte", vir: "Virement / Wero" },
};

/* ---------- serveur ---------- */
async function appel(chemin) {
  const jeton = await IDB.get("jeton");
  const r = await fetch(chemin, { headers: { Authorization: "Bearer " + jeton }, cache: "no-store" });
  if (r.status === 401) throw Object.assign(new Error("non associé"), { code: 401 });
  if (!r.ok) throw new Error("PC injoignable");
  return r.json();
}

async function rafraichir() {
  if (!(await IDB.get("jeton"))) { afficher("associer"); return majEtat(null); }
  afficher("saisie");
  const r = await synchroniser();
  if (r.raison === "non_associe") return desassocier();
  for (const x of r.retours || []) {
    if (x.reponse && x.reponse.deja_dans_releve) {
      const b = x.reponse.deja_dans_releve;
      toast(`${eur(x.data.montant)} : déjà dans le relevé (${b.libelle.slice(0, 40)}), pas ajoutée en double`);
    } else if (x.statut === 400) toast(`Saisie refusée : ${x.reponse.erreur || "erreur"}`);
  }
  if (r.ok) {
    try {
      etat = await appel("/api/mobile/etat");
      await IDB.set("etat", etat);
      await IDB.set("vu", new Date().toISOString());
    } catch (e) {
      if (e.code === 401) return desassocier();
    }
  }
  await majEtat(r);
  rendre();
}

async function majEtat(r) {
  const file = (await IDB.get("file")) || [];
  const b = $("#etat"), t = $("#etat-texte");
  const n = file.filter((x) => x.type === "ajout").length;
  if (r && r.ok && !file.length) { b.className = "etat ok"; t.textContent = "À jour"; }
  else if (n) { b.className = "etat attente"; t.textContent = `${n} en attente`; }
  else if (!(await IDB.get("jeton"))) { b.className = "etat"; t.textContent = "Non associé"; }
  else { b.className = "etat ko"; t.textContent = "PC injoignable"; }
  const vu = await IDB.get("vu");
  b.title = vu ? `Dernier contact avec le PC : ${new Date(vu).toLocaleString("fr-FR")}` : "Jamais synchronisé";
}

async function desassocier() {
  await IDB.del("jeton");
  afficher("associer");
}

function afficher(v) {
  $("#vue-associer").hidden = v !== "associer";
  $("#vue-saisie").hidden = v !== "saisie";
}

/* ---------- rendu ---------- */
async function rendre() {
  const cache = (await IDB.get("etat")) || etat;
  etat = cache;
  rendreCategories();
  await rendreListe();
  rendreMois();
}

function rendreCategories() {
  const zone = $("#cats");
  let cats = (sens === "rembours" ? etat.categories_rembours : etat.categories) || [];
  const coche = zone.querySelector("input:checked")?.value;
  const choix = (coche && cats.includes(coche) ? coche : null) || derniereCat?.[sens] || (sens === "rembours" ? cats[0] : null);
  const visibles = toutesCats ? cats : cats.slice(0, NB_CATS);
  if (choix && !visibles.includes(choix) && cats.includes(choix)) visibles.push(choix);
  zone.replaceChildren(...visibles.map((c) => h("label", {},
    h("input", { type: "radio", name: "cat", value: c, checked: c === choix, required: true }), h("span", {}, c))));
  $("#plus-cats").hidden = toutesCats || cats.length <= NB_CATS;
  if (!cats.length) zone.replaceChildren(h("p", { class: "vide" }, "Catégories pas encore chargées : connecte-toi une fois au PC."));
}

async function rendreListe() {
  const file = (await IDB.get("file")) || [];
  const rejets = (await IDB.get("rejets")) || [];
  const suppr = new Set(file.filter((x) => x.type === "suppr").map((x) => x.uid));
  const locales = file.filter((x) => x.type === "ajout").map((x) => ({
    uid: x.uid, date: x.data.date, libelle: x.data.libelle || x.data.categorie, categorie: x.data.categorie,
    montant: +x.data.montant, moyen: x.data.moyen, recu: x.data.sens === "rembours", etat: "local" }));
  const connues = new Set(locales.map((x) => x.uid));
  const serveur = (etat.saisies || []).filter((x) => !connues.has(x.uid) && !suppr.has(x.uid))
    .map((x) => ({ ...x, moyen: COMPTE_MOYEN[x.compte], recu: x.type === "Revenu" }));
  const tout = [...locales, ...serveur].sort((a, b) => b.date.localeCompare(a.date)).slice(0, 25);
  const ETATS = { local: ["pas encore envoyée", "attente"], en_attente: ["attend le relevé", ""],
    definitive: ["espèces", ""], non_retrouvee: ["absente du relevé", "ko"] };
  const items = tout.map((x) => h("li", {},
    h("div", { class: "g" }, h("b", {}, x.libelle),
      h("small", {}, `${dateCourte(x.date)} · ${x.categorie} · ${MOYENS[x.moyen] || ""}`,
        h("span", { class: "tag " + ETATS[x.etat][1] }, ETATS[x.etat][0]))),
    h("span", { class: "m" + (x.recu ? " recu" : "") }, (x.recu ? "+ " : "") + eur(x.montant)),
    h("button", { class: "x", type: "button", "aria-label": `Supprimer ${x.libelle} ${eur(x.montant)}`,
      onclick: () => supprimer(x) }, "×")));
  const rej = rejets.slice(0, 3).map((x) => h("li", {},
    h("div", { class: "g" }, h("b", {}, x.data ? `${x.data.libelle || x.data.categorie}` : "Suppression"),
      h("small", {}, x.erreur, h("span", { class: "tag ko" }, "refusée"))),
    h("span", { class: "m" }, x.data ? eur(+x.data.montant) : ""),
    h("button", { class: "x", type: "button", "aria-label": "Effacer ce message",
      onclick: async () => { await IDB.set("rejets", rejets.filter((r) => r !== x)); rendreListe(); } }, "×")));
  $("#liste").replaceChildren(...rej, ...(items.length ? items : [h("li", { class: "vide" }, "Aucune saisie pour l'instant.")]));
}

function rendreMois() {
  const m = etat.mois;
  $("#carte-mois").hidden = !m;
  if (!m) return;
  const [y, mm] = m.mois.split("-");
  $("#mois-titre").textContent = `${MOIS[+mm - 1][0].toUpperCase()}${MOIS[+mm - 1].slice(1)} ${y}`;
  const ratio = m.budget ? m.depense / m.budget : 0;
  $("#mois-sous").textContent = `${eur(m.depense)} dépensés sur ${eur(m.budget)} de budget · relevé + saisies du téléphone`;
  const barre = $("#jauge-barre");
  barre.style.width = Math.min(100, ratio * 100) + "%";
  barre.style.background = ratio > 1 ? "var(--critique)" : ratio > m.avancement + 0.05 ? "var(--attention)" : "var(--bon)";
  $("#jauge-attendu").style.left = `calc(${m.avancement * 100}% - 1px)`;
  $("#mois-lignes").replaceChildren(...m.lignes.filter((l) => l.depense > 0).slice(0, 6).map((l) => {
    const r = l.budget ? l.depense / l.budget : 0;
    return h("li", {}, h("span", {}, l.categorie),
      h("span", { class: r > 1 ? "depasse" : "" }, eur(l.depense) + (l.budget ? ` / ${Math.round(l.budget)} €` : "")),
      h("span", { class: "barre" }, h("i", { style: `width:${Math.min(100, r * 100)}%;${r > 1 ? "background:var(--critique)" : ""}` })));
  }));
}

/* ---------- actions ---------- */
async function ajouter(e) {
  e.preventDefault();
  const montant = parseFloat($("#montant").value.replace(/\s/g, "").replace(",", "."));
  const cat = $("#cats input:checked")?.value;
  const msg = $("#msg");
  msg.className = "msg erreur";
  if (!(montant > 0)) { msg.textContent = "Indique un montant."; $("#montant").focus(); return; }
  if (!cat) { msg.textContent = "Choisis une catégorie."; return; }
  const data = { montant: Math.round(montant * 100) / 100, categorie: cat, sens,
    moyen: document.querySelector("input[name=moyen]:checked").value,
    libelle: $("#libelle").value.trim(), date: $("#date").value || aujourdhui() };
  const file = (await IDB.get("file")) || [];
  file.push({ type: "ajout", uid: uid(), data });
  await IDB.set("file", file);
  derniereCat = { ...derniereCat, [sens]: cat };
  await IDB.set("derniere", { cat: derniereCat, moyen: data.moyen });
  $("#montant").value = ""; $("#libelle").value = ""; $("#date").value = aujourdhui();
  msg.className = "msg";
  msg.textContent = sens === "rembours" ? `+ ${eur(data.montant)} reçus · ${cat} : enregistré.`
    : `${eur(data.montant)} · ${cat} enregistrée.`;
  await rendreListe();
  demanderEnvoiArrierePlan();
  rafraichir();
}

function changerSens(s) {
  sens = s;
  const L = LIBELLES[s];
  $("#form").classList.toggle("rembours", s === "rembours");
  $("#libelle").placeholder = L.lib;
  $("#lib-carte").textContent = L.carte;
  $("#lib-virement").textContent = L.vir;
  $("#montant").setAttribute("aria-label", s === "rembours" ? "Montant reçu en euros" : "Montant en euros");
  if (s === "rembours") document.querySelector("input[name=moyen][value=virement]").checked = true;
  $("#msg").textContent = "";
  toutesCats = false;
  $("#cats").replaceChildren();
  rendreCategories();
}

/* ---------- thème clair / sombre (même réglage que le tableau de bord) ---------- */
const themeSombre = () => (document.documentElement.dataset.theme
  || (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light")) === "dark";
function majTheme() {
  const sombre = themeSombre(), b = $("#bascule-theme");
  b.classList.toggle("sombre", sombre);
  b.setAttribute("aria-label", sombre ? "Passer au thème clair" : "Passer au thème sombre");
  document.querySelector("meta[name=theme-color]").content = sombre ? "#111510" : "#2f5a3c";
}
function basculerTheme() {
  const t = themeSombre() ? "light" : "dark";
  document.documentElement.dataset.theme = t;
  try { localStorage.setItem("fin-theme", t); } catch { /* stockage indisponible */ }
  majTheme();
}

async function supprimer(x) {
  if (!confirm(`Supprimer « ${x.libelle} » (${x.recu ? "+ " : ""}${eur(x.montant)}) ?`)) return;
  let file = (await IDB.get("file")) || [];
  if (x.etat === "local") file = file.filter((f) => f.uid !== x.uid);
  else file.push({ type: "suppr", uid: x.uid });
  await IDB.set("file", file);
  await rendreListe();
  rafraichir();
}

async function associer(code) {
  const msg = $("#associer-msg");
  msg.className = "msg"; msg.textContent = "Association…";
  try {
    const r = await fetch("/api/mobile/associer", { method: "POST",
      headers: { "Content-Type": "application/json", "X-Finances": "1" },
      body: JSON.stringify({ code, nom: nomAppareil() }) });
    const j = await r.json();
    if (!r.ok) throw new Error(j.erreur || "refusé");
    await IDB.set("jeton", j.jeton);
    history.replaceState(null, "", "/m/");
    msg.textContent = "";
    toast("Téléphone associé ✓");
    rafraichir();
  } catch (e) {
    msg.className = "msg erreur";
    msg.textContent = e instanceof TypeError ? "PC injoignable : Tailscale est-il actif sur les deux appareils ?" : e.message;
  }
}

function nomAppareil() {
  const ua = navigator.userAgent;
  const m = ua.match(/Android[^;)]*;\s*([^;)]+)/) || ua.match(/(iPhone|iPad)/);
  return m ? m[1].trim() : "Téléphone";
}

async function demanderEnvoiArrierePlan() {
  try {
    const reg = await navigator.serviceWorker?.ready;
    if (reg && "sync" in reg) await reg.sync.register("envoyer-depenses");
  } catch { /* non pris en charge (iPhone) : envoi à l'ouverture */ }
}

/* ---------- démarrage ---------- */
async function demarrer() {
  $("#date").value = aujourdhui();
  $("#date").max = aujourdhui();
  $("#form").addEventListener("submit", ajouter);
  $("#plus-cats").addEventListener("click", () => { toutesCats = true; rendreCategories(); });
  $("#etat").addEventListener("click", rafraichir);
  $("#bascule-theme").addEventListener("click", basculerTheme);
  matchMedia("(prefers-color-scheme: dark)").addEventListener("change", majTheme);
  majTheme();
  document.querySelectorAll("input[name=sens]").forEach((el) => el.addEventListener("change", () => changerSens(el.value)));
  $("#form-associer").addEventListener("submit", (e) => { e.preventDefault(); associer($("#code").value.trim()); });
  const der = await IDB.get("derniere");
  if (der) {
    derniereCat = typeof der.cat === "string" ? { depense: der.cat } : der.cat || {};
    const r = document.querySelector(`input[name=moyen][value="${der.moyen}"]`);
    if (r) r.checked = true;
  }
  if ("serviceWorker" in navigator) {
    navigator.serviceWorker.register("/m/sw.js", { scope: "/m/" }).then(async (reg) => {
      try {   // Android : envoi périodique même appli fermée (si le navigateur l'autorise)
        if ("periodicSync" in reg) await reg.periodicSync.register("envoyer-depenses", { minInterval: 3 * 3600 * 1000 });
      } catch { /* refusé : pas grave */ }
    }).catch(() => {});
  }
  const code = new URLSearchParams(location.hash.slice(1)).get("code");
  if (code && !(await IDB.get("jeton"))) { afficher("associer"); $("#code").value = code; return associer(code); }
  if (code) history.replaceState(null, "", "/m/");
  if (await IDB.get("jeton")) { afficher("saisie"); await rendre(); await majEtat(null); }
  rafraichir();
  window.addEventListener("online", rafraichir);
  document.addEventListener("visibilitychange", () => { if (!document.hidden) rafraichir(); });
  setInterval(async () => { if (!document.hidden && ((await IDB.get("file")) || []).length) rafraichir(); }, 30000);
}
demarrer();
