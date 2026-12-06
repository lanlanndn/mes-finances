"use strict";
/* Tableau de bord finances — vanilla JS, graphiques SVG faits main. */

const $ = (s) => document.querySelector(s);
const SVGNS = "http://www.w3.org/2000/svg";
const MOIS_COURTS = ["janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août", "sept.", "oct.", "nov.", "déc."];
const MOIS_LONGS = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre", "novembre", "décembre"];

const etat = { mois: null, dash: null, meta: null, vue: "tableau" };

/* ---------- utilitaires ---------- */
function h(tag, attrs = {}, ...enfants) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k === "class") el.className = v;
    else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (k === "style") el.style.cssText = v;
    else el.setAttribute(k, v === true ? "" : v);
  }
  for (const e of enfants.flat()) if (e !== null && e !== undefined && e !== false)
    el.append(e instanceof Node ? e : document.createTextNode(String(e)));
  return el;
}
function s(tag, attrs = {}, ...enfants) {
  const el = document.createElementNS(SVGNS, tag);
  for (const [k, v] of Object.entries(attrs)) if (v !== null && v !== undefined) el.setAttribute(k, v);
  for (const e of enfants.flat()) if (e) el.append(e instanceof Node ? e : document.createTextNode(String(e)));
  return el;
}
const fmt0 = new Intl.NumberFormat("fr-FR", { maximumFractionDigits: 0 });
const fmt2 = new Intl.NumberFormat("fr-FR", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const eur = (v, dec = false) => (v === null || v === undefined) ? "—" : (dec ? fmt2 : fmt0).format(v) + " €";
const eurSigne = (v, dec = false) => (v > 0 ? "+" : v < 0 ? "−" : "") + eur(Math.abs(v), dec);
const moisCourt = (m) => { const [y, mm] = m.split("-"); return `${MOIS_COURTS[+mm - 1]} ${y.slice(2)}`; };
const moisLong = (m) => { const [y, mm] = m.split("-"); return `${MOIS_LONGS[+mm - 1]} ${y}`; };
const dateFr = (d) => { const [y, m, j] = d.split("-"); return `${j}/${m}/${y}`; };
const dateMois = (d) => moisLong(d.slice(0, 7));

async function api(chemin) {
  const r = await fetch(chemin);
  const j = await r.json();
  if (!r.ok) throw new Error(j.erreur || r.statusText);
  return j;
}
async function post(chemin, corps, brut = false, entetes = {}) {
  const r = await fetch(chemin, {
    method: "POST",
    headers: { "X-Finances": "1", "Content-Type": brut ? "application/octet-stream" : "application/json", ...entetes },
    body: brut ? corps : JSON.stringify(corps),
  });
  const j = await r.json();
  if (!r.ok) throw new Error(j.erreur || r.statusText);
  return j;
}
let toastTimer;
function toast(msg) {
  const t = $("#toast");
  t.textContent = msg; t.hidden = false;
  clearTimeout(toastTimer); toastTimer = setTimeout(() => (t.hidden = true), 3200);
}
function erreur(e) { console.error(e); toast("Erreur : " + e.message); }

/* ---------- infobulle ---------- */
const bulle = $("#infobulle");
function montrerBulle(ev, titre, lignes) {
  bulle.replaceChildren(h("div", { class: "t" }, titre),
    ...lignes.map(([lib, val, couleur]) => h("div", { class: "l" },
      h("span", {}, couleur ? h("i", { style: `display:inline-block;width:8px;height:8px;border-radius:2px;margin-right:6px;background:${couleur}` }) : null, lib),
      h("b", {}, val))));
  bulle.hidden = false;
  const r = bulle.getBoundingClientRect();
  let x = ev.clientX + 14, y = ev.clientY + 14;
  if (x + r.width > innerWidth - 8) x = ev.clientX - r.width - 14;
  if (y + r.height > innerHeight - 8) y = ev.clientY - r.height - 14;
  bulle.style.left = x + "px"; bulle.style.top = y + "px";
}
const cacherBulle = () => (bulle.hidden = true);
const css = (v) => getComputedStyle(document.documentElement).getPropertyValue(v).trim();

/* ---------- échelles ---------- */
function graduations(min, max, n = 5) {
  if (min === max) { max = min + 1; }
  const brut = (max - min) / n;
  const p = Math.pow(10, Math.floor(Math.log10(brut)));
  const pas = [1, 2, 2.5, 5, 10].map((k) => k * p).find((k) => brut <= k);
  const lo = Math.floor(min / pas) * pas, hi = Math.ceil(max / pas) * pas;
  const t = [];
  for (let v = lo; v <= hi + pas / 2; v += pas) t.push(Math.round(v * 100) / 100);
  return t;
}
const fmt1 = new Intl.NumberFormat("fr-FR", { maximumFractionDigits: 1 });
const etiquetteAxe = (v) => Math.abs(v) >= 1000 ? fmt1.format(v / 1000) + " k" : fmt0.format(v);

/* ---------- graphique : barres groupées par mois ---------- */
function graphMensuel(el, serie, budget, moisSel) {
  const donnees = serie.slice(-13);
  if (!donnees.length) { el.replaceChildren(h("p", { class: "vide" }, "Pas encore de données : importez un relevé.")); return; }
  const W = 640, H = 250, m = { g: 44, d: 8, h: 10, b: 26 };
  const max = Math.max(budget, ...donnees.map((d) => Math.max(d.revenus, d.hors_scolarite)));
  const ticks = graduations(0, max * 1.05, 4);
  const y = (v) => m.h + (H - m.h - m.b) * (1 - v / ticks[ticks.length - 1]);
  const pasX = (W - m.g - m.d) / donnees.length;
  const lb = Math.min(16, (pasX - 10) / 2);
  const svg = s("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": "Revenus et train de vie par mois" });
  const g = s("g", { class: "grille" });
  ticks.forEach((t) => {
    g.append(s("line", { x1: m.g, x2: W - m.d, y1: y(t), y2: y(t) }));
    svg.append(s("text", { x: m.g - 6, y: y(t) + 4, "text-anchor": "end" }, etiquetteAxe(t)));
  });
  svg.prepend(g);
  const c1 = css("--serie-1"), c2 = css("--serie-2");
  donnees.forEach((d, i) => {
    const x0 = m.g + i * pasX + (pasX - 2 * lb - 2) / 2;
    const actif = d.mois === moisSel;
    const grp = s("g", { opacity: actif ? 1 : 0.62 });
    [[d.revenus, c1, 0], [d.hors_scolarite, c2, lb + 2]].forEach(([v, c, dx]) => {
      const hv = Math.max(0, y(0) - y(Math.max(v, 0)));
      if (hv > 0) grp.append(s("path", { d: barreArrondie(x0 + dx, y(0) - hv, lb, hv, 4), fill: c }));
    });
    svg.append(grp);
    const lbl = s("text", { x: m.g + i * pasX + pasX / 2, y: H - 8, "text-anchor": "middle",
      style: actif ? `fill:${css("--encre")};font-weight:700` : null }, moisCourt(d.mois));
    svg.append(lbl);
    const zone = s("rect", { x: m.g + i * pasX, y: m.h, width: pasX, height: H - m.h - m.b + 18, fill: "transparent",
      style: "cursor:pointer" });
    zone.addEventListener("pointermove", (ev) => montrerBulle(ev, moisLong(d.mois), [
      ["Revenus", eur(d.revenus), c1], ["Train de vie", eur(d.hors_scolarite), c2],
      ["Scolarité", eur(d.scolarite)], ["Solde du mois", eurSigne(d.solde)],
      ...(d.pret ? [["Prêt débloqué", eur(d.pret)]] : [])]));
    zone.addEventListener("pointerleave", cacherBulle);
    zone.addEventListener("click", () => choisirMois(d.mois));
    svg.append(zone);
  });
  svg.append(s("line", { class: "base", x1: m.g, x2: W - m.d, y1: y(0), y2: y(0) }));
  svg.append(s("line", { x1: m.g, x2: W - m.d, y1: y(budget), y2: y(budget), stroke: css("--encre-2"),
    "stroke-width": 1.5, "stroke-dasharray": "5 4", "pointer-events": "none" }));
  svg.append(s("text", { x: m.g + 4, y: y(budget) - 5, "text-anchor": "start", style: `fill:${css("--encre-2")};paint-order:stroke;stroke:${css("--surface")};stroke-width:3px` },
    `budget ${eur(budget)}`));
  el.replaceChildren(svg, h("div", { class: "legende" },
    h("span", {}, h("i", { style: `background:${c1}` }), "Revenus"),
    h("span", {}, h("i", { style: `background:${c2}` }), "Train de vie (hors scolarité)"),
    h("span", {}, h("i", { class: "trait" }), "Budget cible")));
}
function barreArrondie(x, y, w, hgt, r) {
  r = Math.min(r, w / 2, hgt);
  return `M${x},${y + hgt}V${y + r}Q${x},${y} ${x + r},${y}H${x + w - r}Q${x + w},${y} ${x + w},${y + r}V${y + hgt}Z`;
}

/* ---------- graphique : lignes avec réticule ---------- */
function graphLignes(el, points, series) {
  if (!points.length) { el.replaceChildren(h("p", { class: "vide" }, "Pas encore de données : importez un relevé.")); return; }
  const W = 640, H = 250, m = { g: 50, d: 92, h: 12, b: 26 };
  const vals = points.flatMap((p) => series.map((sr) => p[sr.cle]));
  const ticks = graduations(Math.min(0, ...vals), Math.max(0, ...vals), 5);
  const lo = ticks[0], hi = ticks[ticks.length - 1];
  const y = (v) => m.h + (H - m.h - m.b) * (1 - (v - lo) / (hi - lo));
  const x = (i) => m.g + (points.length === 1 ? 0 : i * (W - m.g - m.d) / (points.length - 1));
  const svg = s("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": "Évolution du disponible et du patrimoine net" });
  const g = s("g", { class: "grille" });
  ticks.forEach((t) => {
    g.append(s("line", { x1: m.g, x2: W - m.d, y1: y(t), y2: y(t) }));
    svg.append(s("text", { x: m.g - 6, y: y(t) + 4, "text-anchor": "end" }, etiquetteAxe(t)));
  });
  svg.append(g);
  svg.append(s("line", { class: "base", x1: m.g, x2: W - m.d, y1: y(0), y2: y(0), "stroke-width": 1.5 }));
  const pasLbl = Math.ceil(points.length / 7);
  points.forEach((p, i) => {
    if (i % pasLbl === 0 || i === points.length - 1)
      svg.append(s("text", { x: x(i), y: H - 8, "text-anchor": "middle" }, moisCourt(p.mois)));
  });
  const fins = [];
  series.forEach((sr) => {
    const c = css(sr.couleur);
    svg.append(s("path", { d: points.map((p, i) => `${i ? "L" : "M"}${x(i)},${y(p[sr.cle])}`).join(""),
      fill: "none", stroke: c, "stroke-width": 2, "stroke-linejoin": "round", "stroke-linecap": "round" }));
    const dern = points[points.length - 1];
    svg.append(s("circle", { cx: x(points.length - 1), cy: y(dern[sr.cle]), r: 4, fill: c, stroke: css("--surface"), "stroke-width": 2 }));
    fins.push({ y: y(dern[sr.cle]), txt: `${sr.court} ${eur(dern[sr.cle])}` });
  });
  // étiquettes de fin sans chevauchement
  fins.sort((a, b) => a.y - b.y);
  for (let i = 1; i < fins.length; i++) if (fins[i].y - fins[i - 1].y < 14) fins[i].y = fins[i - 1].y + 14;
  fins.forEach((f) => svg.append(s("text", { x: x(points.length - 1) + 8, y: f.y + 4, style: `fill:${css("--encre-2")}` }, f.txt)));
  // réticule
  const reticule = s("line", { y1: m.h, y2: H - m.b, stroke: css("--axe"), "stroke-width": 1, visibility: "hidden" });
  const marques = series.map((sr) => s("circle", { r: 4, fill: css(sr.couleur), stroke: css("--surface"), "stroke-width": 2, visibility: "hidden" }));
  svg.append(reticule, ...marques);
  const zone = s("rect", { x: m.g - 10, y: 0, width: W - m.g - m.d + 20, height: H, fill: "transparent" });
  zone.addEventListener("pointermove", (ev) => {
    const r = svg.getBoundingClientRect();
    const px = (ev.clientX - r.left) * W / r.width;
    const i = Math.max(0, Math.min(points.length - 1, Math.round((px - m.g) / ((W - m.g - m.d) / Math.max(1, points.length - 1)))));
    const p = points[i];
    reticule.setAttribute("x1", x(i)); reticule.setAttribute("x2", x(i)); reticule.setAttribute("visibility", "visible");
    marques.forEach((mk, k) => { mk.setAttribute("cx", x(i)); mk.setAttribute("cy", y(p[series[k].cle])); mk.setAttribute("visibility", "visible"); });
    montrerBulle(ev, `fin ${moisLong(p.mois)}` + (p.date.slice(8) !== "31" && p.date.slice(8) !== "30" ? ` (au ${dateFr(p.date)})` : ""),
      [...series.map((sr) => [sr.nom, eur(p[sr.cle]), css(sr.couleur)]), ["Compte courant", eur(p.courant)], [etat.dash?.prets ? "Dette de prêt" : "Prêt reçu cumulé", eur(p.pret_recu)]]);
  });
  zone.addEventListener("pointerleave", () => { cacherBulle(); reticule.setAttribute("visibility", "hidden"); marques.forEach((mk) => mk.setAttribute("visibility", "hidden")); });
  svg.append(zone);
  el.replaceChildren(svg, h("div", { class: "legende" },
    ...series.map((sr) => h("span", {}, h("i", { class: "ligne", style: `background:${css(sr.couleur)}` }), sr.nom))));
}

/* ---------- vue tableau de bord ---------- */
function pastille(niveau) {
  const sym = { good: "✓", warning: "!", serious: "!", critical: "✕" }[niveau] || "i";
  return h("span", { class: `pastille ${niveau}`, "aria-hidden": "true" }, sym);
}
function kpi(lib, val, ...det) { return h("div", { class: "kpi" }, h("div", { class: "lib" }, lib), h("div", { class: "val" }, val), ...det); }
function etatTexte(bon, txt) {
  return h("div", { class: `etat ${bon ? "bon" : "mauvais"}` }, pastille(bon ? "good" : "critical"), txt);
}

function rendreTableau(d) {
  const r = d.resume, b = d.bilan, P = d.params;
  // note
  const morceaux = [`Données jusqu'au ${dateFr(d.derniere_operation)}`];
  if (!d.mois_complet) morceaux.push(`${moisLong(d.mois)} est en cours`);
  if (d.provisoire_dans_mois) morceaux.push("la carte de ce mois n'est pas encore détaillée (un encours provisoire la remplace)");
  $("#note-donnees").textContent = morceaux.join(" · ");
  // alertes
  $("#alertes").replaceChildren(...d.alertes.map((a) => {
    const el = h("span", { class: "alerte", "data-vue": a.texte.includes("à classer") ? "aclasser" : null }, pastille(a.niveau), a.texte);
    if (el.dataset.vue) el.addEventListener("click", () => afficherVue("aclasser"));
    return el;
  }));
  if (!d.alertes.length) $("#alertes").append(h("span", { class: "alerte" }, pastille("good"), "Aucune alerte ce mois-ci"));

  // KPI
  const ratio = d.budget_hors_scolarite ? r.hors_scolarite / d.budget_hors_scolarite : 0;
  const rythme = d.rythme;
  const kpis = [
    kpi("Solde du mois", eurSigne(r.solde),
      etatTexte(r.solde >= 0, r.solde >= 0 ? "Tu as gagné de l'argent" : "Tu as perdu de l'argent"),
      h("div", { class: "det" }, `Revenus ${eur(r.revenus)} · dépenses ${eur(r.depenses)}` + (r.scolarite ? ` dont scolarité ${eur(r.scolarite)}` : ""))),
    kpi("Train de vie (hors scolarité)", eur(r.hors_scolarite),
      h("div", { class: "jauge" }, h("span", { class: ratio > 1 ? "depasse" : "", style: `width:${Math.min(100, ratio * 100)}%` })),
      h("div", { class: "det" }, `${fmt0.format(ratio * 100)} % du budget de ${eur(d.budget_hors_scolarite)}`
        + (d.projection ? ` · projection fin de mois ${eur(d.projection.hors_scolarite)}` : ""))),
    kpi("Argent disponible", eur(b.disponible),
      h("div", { class: "det" }, `Courant ${eur(b.comptes["Compte courant"])} · livrets ${eur(b.epargne)}`
        + (b.comptes["Encours carte"] ? ` · carte à débiter ${eur(b.comptes["Encours carte"])}` : "")),
      h("div", { class: "det" }, `au ${dateFr(d.jour_bilan)}`)),
    kpi(`Évolution du patrimoine (moy. ${rythme.mois_pris.length} mois)`,
      rythme.variation_patrimoine === null ? "—" : eurSigne(rythme.variation_patrimoine) + "/mois",
      rythme.variation_patrimoine === null ? null : etatTexte(rythme.variation_patrimoine >= 0,
        rythme.variation_patrimoine >= 0 ? "Ton patrimoine progresse" : "Ton patrimoine fond"),
      h("div", { class: "det" }, `Patrimoine net ${eur(b.patrimoine_net)} (${d.prets ? "dette de prêt" : "prêt reçu"} ${eur(b.pret_recu)})`)),
    d.epuisement
      ? kpi("Autonomie au rythme actuel", `≈ ${fmt0.format(d.epuisement.mois)} mois`,
          etatTexte(false, `Disponible à zéro vers ${dateMois(d.epuisement.date)}`),
          h("div", { class: "det" }, (d.prets ? (d.epuisement.avec_prets ? "Mensualités de prêt comprises." : "Avant même les mensualités de prêt.") : +P.pret_total > 0 ? (b.pret_recu >= +P.pret_total - 1 ? "Prêt étudiant entièrement débloqué, plus de renfort à attendre." : "Sans nouveau déblocage du prêt.") : "Sans nouveau revenu exceptionnel.") + ` Déficit moyen ${eur(rythme.deficit_total)}/mois, scolarité comprise.`))
      : kpi("Autonomie au rythme actuel", "Stable", etatTexte(true, "Tes revenus couvrent tes dépenses"),
          h("div", { class: "det" }, `Réserve : ${d.autonomie_mois ?? "—"} mois de train de vie (objectif ${P.reserve_mois})`)),
    !+P.reference_hors_scolarite
      ? kpi("Économies depuis le plan", "—",
          h("div", { class: "det" }, "Indique ton train de vie mensuel « avant » dans Réglages pour mesurer tes économies."))
      : d.economies.length
      ? kpi("Économies depuis le plan", eurSigne(d.economies[d.economies.length - 1].cumul),
          etatTexte(d.economies[d.economies.length - 1].cumul >= 0, `Ce mois : ${eurSigne(d.economies[d.economies.length - 1].economie)}`),
          h("div", { class: "det" }, `Par rapport à ${eur(+P.reference_hors_scolarite)}/mois de train de vie avant le plan`))
      : kpi("Économies depuis le plan", "—",
          h("div", { class: "det" }, `Le plan démarre en ${moisLong(P.debut_plan)}. Référence : ${eur(+P.reference_hors_scolarite)}/mois de train de vie.`)),
  ];
  $("#kpis").replaceChildren(...kpis);

  // graphiques
  const idx = d.serie.findIndex((x) => x.mois === d.mois);
  graphMensuel($("#graph-mensuel"), d.serie.slice(0, idx + 1), d.budget_hors_scolarite, d.mois);
  const pts = d.patrimoine.filter((p) => p.mois <= d.mois);
  graphLignes($("#graph-patrimoine"), pts, [
    { cle: "disponible", nom: "Disponible", court: "dispo.", couleur: "--serie-1" },
    { cle: "patrimoine_net", nom: "Patrimoine net", court: "net", couleur: "--serie-2" },
  ]);

  // catégories
  $("#titre-cat-mois").textContent = "· " + moisLong(d.mois);
  const maxCat = Math.max(1, ...d.categories.filter((c) => !c.scolarite).map((c) => Math.max(c.depense, c.budget || 0)));
  const lignes = [h("div", { class: "cat cat-entete" }, h("span", {}, "Catégorie"), h("span", {}, ""),
    h("span", { class: "m" }, "Dépensé / budget"), h("span", { class: "moy" }, "moy. 3 mois préc."))];
  d.categories.forEach((c) => {
    const echelle = c.scolarite ? Math.max(c.depense, c.budget || 0, 1) : maxCat;
    const dep = c.budget && c.depense > c.budget;
    const el = h("div", { class: "cat", title: "Voir les opérations" },
      h("span", { class: "nom" }, c.categorie),
      h("span", { class: "barre-cat" },
        h("span", { class: dep ? "depasse" : "", style: `width:${Math.max(0, Math.min(100, c.depense / echelle * 100))}%` }),
        c.budget ? h("em", { style: `left:calc(${Math.min(100, c.budget / echelle * 100)}% - 1px)` }) : null),
      h("span", { class: "m" }, eur(c.depense), h("span", { class: "muet" }, c.budget ? ` / ${eur(c.budget)}` : "")),
      h("span", { class: "moy" }, eur(c.moyenne_3m)));
    el.addEventListener("click", () => { $("#f-categorie").value = c.categorie; $("#f-tous-mois").checked = false; afficherVue("operations"); });
    el.addEventListener("pointermove", (ev) => montrerBulle(ev, c.categorie, [
      ["Dépensé", eur(c.depense, true)], ["Budget", c.budget ? eur(c.budget) : "—"],
      ["Écart", c.budget ? eurSigne(c.budget - c.depense) : "—"], ["Moyenne 3 mois précédents", eur(c.moyenne_3m)]]));
    el.addEventListener("pointerleave", cacherBulle);
    lignes.push(el);
  });
  $("#categories").replaceChildren(...lignes);

  $("#top-depenses").replaceChildren(...(d.top_depenses.length ? d.top_depenses.map((o) => h("li", {},
    h("span", { class: "g" }, o.libelle, h("small", {}, `${dateFr(o.date)} · ${o.categorie}`)),
    h("span", { class: "d" }, eur(o.montant, true)))) : [h("li", {}, h("span", { class: "g muet" }, "Aucune dépense"))]));

  const ab = d.abonnements;
  $("#abonnements").replaceChildren(...ab.liste.map((a) => h("li", {},
    h("span", { class: "g" }, a.marchand, h("small", {}, `${a.categorie} · ${a.mois} mois sur 6`)),
    h("span", { class: "d" }, `≈ ${eur(a.mensuel, true)}/mois`))),
    h("li", { class: "total" }, h("span", { class: "g" }, "Total estimé"), h("span", { class: "d" }, `${eur(ab.total)}/mois · ${eur(ab.total * 12)}/an`)));

  const totRev = d.revenus.reduce((a, x) => a + x.montant, 0);
  $("#revenus").replaceChildren(...d.revenus.map((x) => h("li", {}, h("span", { class: "g" }, x.categorie), h("span", { class: "d" }, eur(x.montant, true)))),
    h("li", { class: "total" }, h("span", { class: "g" }, "Total"), h("span", { class: "d" }, eur(totRev, true))));
}

/* ---------- sélecteurs de catégorie ---------- */
function selectCategorie(valeur, surChange, avecVide = false) {
  const sel = h("select", { "aria-label": "Catégorie" });
  if (avecVide) sel.append(h("option", { value: "" }, "— choisir —"));
  const groupes = {};
  for (const c of etat.meta.categories) (groupes[c.type] ??= []).push(c);
  for (const [type, cats] of Object.entries(groupes)) {
    const og = h("optgroup", { label: type });
    cats.forEach((c) => og.append(h("option", { value: c.nom, selected: c.nom === valeur }, c.nom)));
    sel.append(og);
  }
  sel.addEventListener("change", () => sel.value && surChange(sel.value));
  return sel;
}
function montantCellule(o) {
  const signe = o.type === "Revenu" || o.type === "Prêt reçu" ? 1 : o.type === "Interne" ? Math.sign(o.montant) : -1;
  const v = o.type === "Interne" ? o.montant : signe * o.montant;
  return h("td", { class: "m" + (v > 0 ? " pos" : "") }, eurSigne(v, true));
}
async function classer(ids, categorie, memoriser, precision = "") {
  const r = await post("/api/classer", { ids, categorie, regle: memoriser ? "auto" : null, precision: precision.trim() || null });
  toast(`Classé dans « ${categorie} »` + (r.reclassees_auto ? ` · ${r.reclassees_auto} autre(s) classée(s) automatiquement` : ""));
  await rafraichirMeta();
}

/* ---------- vue opérations ---------- */
async function rendreOperations() {
  const q = new URLSearchParams();
  if (!$("#f-tous-mois").checked) q.set("mois", etat.mois);
  if ($("#f-categorie").value) q.set("categorie", $("#f-categorie").value);
  if ($("#f-compte").value) q.set("compte", $("#f-compte").value);
  if ($("#f-texte").value.trim()) q.set("q", $("#f-texte").value.trim());
  if ($("#f-internes").checked) q.set("internes", "1");
  const { operations } = await api("/api/operations?" + q);
  let dep = 0, rev = 0;
  operations.forEach((o) => { if (o.type === "Dépense") dep += o.montant; else if (o.type === "Revenu") rev += o.montant; });
  $("#ops-resume").textContent = `${operations.length} opération(s)${q.get("mois") ? " en " + moisLong(etat.mois) : ""} · dépenses ${eur(dep, true)} · revenus ${eur(rev, true)}`;
  const t = $("#table-ops");
  t.replaceChildren(h("thead", {}, h("tr", {}, h("th", {}, "Date"), h("th", {}, "Compte"), h("th", {}, "Libellé"),
    h("th", {}, "Catégorie"), h("th", { class: "m" }, "Montant"))),
    h("tbody", {}, ...operations.map((o) => h("tr", {},
      h("td", { class: "num" }, dateFr(o.date)), h("td", {}, o.compte),
      h("td", { class: "lib", title: o.libelle }, o.libelle, o.statut === "provisoire" ? h("span", { class: "tag prov" }, " provisoire") : null,
        o.source === "mobile" ? h("span", { class: "tag prov", title: o.statut === "manuel" ? "Saisie du téléphone, remplacée par la ligne de la banque à l'import du relevé" : "Saisie du téléphone (espèces)" }, o.statut === "manuel" ? " téléphone · attend le relevé" : " téléphone") : null,
        o.source === "mobile" ? h("button", { class: "lien-suppr", title: "Supprimer cette saisie", "aria-label": "Supprimer cette saisie du téléphone",
          onclick: async () => { if (!confirm(`Supprimer la saisie « ${o.libelle} » (${eur(o.montant, true)}) ?`)) return; try { await post("/api/saisie-supprimer", { id: o.id }); toast("Saisie supprimée"); rendreOperations(); } catch (e) { erreur(e); } } }, "×") : null),
      h("td", {}, o.statut === "provisoire" ? h("span", { class: "tag" }, o.categorie)
        : selectCategorie(o.categorie, async (c) => { try { await classer([o.id], c, $("#f-memoriser").checked); rendreOperations(); } catch (e) { erreur(e); } })),
      montantCellule(o)))));
}

/* ---------- vue à classer ---------- */
async function rendreAClasser() {
  const { operations } = await api("/api/operations?statut=a_classer&internes=1");
  const t = $("#table-aclasser");
  $("#valider-tout").disabled = !operations.some((o) => o.suggestion);
  if (!operations.length) {
    t.replaceChildren(h("tbody", {}, h("tr", {}, h("td", {}, "Rien à classer. Tout est trié ✓"))));
    return;
  }
  // les questions de Claude d'abord
  operations.sort((a, b) => (!!b.question - !!a.question) || a.date.localeCompare(b.date));
  t.replaceChildren(h("thead", {}, h("tr", {}, h("th", {}, "Date"), h("th", {}, "Compte"), h("th", {}, "Libellé"),
    h("th", { class: "m" }, "Montant"), h("th", {}, "Suggestion"), h("th", {}, "Précision (facultatif)"), h("th", {}, "Catégorie"))),
    h("tbody", {}, ...operations.map((o) => {
      const precision = h("input", { class: "precision", placeholder: "ex. salle de jeux, cadeau…", value: o.note || "" });
      const go = async (c) => { try { await classer([o.id], c, true, precision.value); rendreAClasser(); } catch (e) { erreur(e); } };
      return h("tr", { class: o.question ? "question" : "" },
        h("td", { class: "num" }, dateFr(o.date)), h("td", {}, o.compte),
        h("td", { class: "lib", title: o.libelle }, o.libelle,
          o.question ? h("div", { class: "q" }, h("b", {}, "Claude demande : "), o.question) : null),
        montantCellule(o),
        h("td", {}, o.suggestion ? h("button", { class: "btn petit", onclick: () => go(o.suggestion) }, "✓ " + o.suggestion) : h("span", { class: "muet" }, "—")),
        h("td", {}, precision),
        h("td", {}, selectCategorie(null, go, true)));
    })));
}

/* ---------- vue budgets ---------- */
const LIB_PARAMS = {
  reference_hors_scolarite: ["Train de vie de référence (€/mois)", "Avant le plan d'économies ; sert à calculer les économies."],
  debut_plan: ["Début du plan d'économies", "Format AAAA-MM."],
  coussin_courant: ["Coussin minimum sur le compte courant (€)", "Alerte en dessous (risque d'agios)."],
  reserve_mois: ["Réserve de sécurité visée (mois)", "En mois de train de vie."],
  fenetre_rythme: ["Mois pris pour les moyennes", "Rythme de dépenses, autonomie, évolution du patrimoine."],
  pret_total: ["Prêt étudiant – montant total (€)", ""],
  pret_ajustement: ["Prêt versé directement à l'école (€)", "Part du prêt qui n'est pas passée par ton compte."],
  debut_suivi: ["Début du suivi", "Format AAAA-MM."],
};
function rendreBudgets() {
  const cats = etat.meta.categories.filter((c) => c.type === "Dépense" && !["À classer"].includes(c.nom));
  const P = etat.meta.params;
  const total = () => cats.filter((c) => c.nom !== P.categorie_scolarite).reduce((a, c) => a + (c.budget || 0), 0);
  const cellTotal = h("td", { class: "m" });
  const majTotal = () => (cellTotal.textContent = eur(total()));
  majTotal();
  $("#table-budgets").replaceChildren(h("thead", {}, h("tr", {}, h("th", {}, "Catégorie"), h("th", { class: "m" }, "Budget / mois"))),
    h("tbody", {}, ...cats.map((c) => {
      const inp = h("input", { type: "number", step: "1", min: "0", value: c.budget ?? "" });
      inp.addEventListener("change", async () => {
        try { await post("/api/budget", { categorie: c.nom, budget: inp.value }); c.budget = inp.value === "" ? null : +inp.value; majTotal(); toast("Budget enregistré"); }
        catch (e) { erreur(e); }
      });
      return h("tr", {}, h("td", {}, c.nom, c.commentaire ? h("small", { class: "muet" }, " · " + c.commentaire) : null), h("td", { class: "m" }, inp));
    }), h("tr", {}, h("td", {}, h("b", {}, "Total hors scolarité")), cellTotal)));
  $("#params").replaceChildren(...Object.entries(LIB_PARAMS).flatMap(([cle, [lib, aide]]) => {
    const inp = h("input", { value: P[cle] ?? "" });
    inp.addEventListener("change", async () => { try { await post("/api/param", { cle, valeur: inp.value }); P[cle] = inp.value; toast("Réglage enregistré"); } catch (e) { erreur(e); } });
    return [h("label", {}, lib, aide ? h("small", {}, aide) : null), inp];
  }));
}

/* ---------- vue import ---------- */
let fichierEnAttente = null;
async function preparerImport(f) {
  if (!f) return;
  fichierEnAttente = f;
  const zone = $("#apercu-import");
  zone.replaceChildren(h("p", { class: "note" }, "Lecture du fichier…"));
  try {
    const buf = await f.arrayBuffer();
    const r = await post("/api/import?simuler=1", buf, true, { "X-Filename": f.name });
    zone.replaceChildren(h("div", { class: "apercu" },
      h("h3", {}, "Aperçu"),
      h("dl", {},
        h("dt", {}, "Période"), h("dd", {}, `${dateFr(r.periode[0])} → ${dateFr(r.periode[1])}`),
        h("dt", {}, "Opérations lues"), h("dd", {}, r.lues),
        h("dt", {}, "Nouvelles"), h("dd", {}, r.ajoutees),
        h("dt", {}, "Déjà connues"), h("dd", {}, r.doublons),
        h("dt", {}, "À classer ensuite"), h("dd", {}, r.a_classer),
        h("dt", {}, "Soldes relevés"), h("dd", {}, r.soldes.map(([d, c, v]) => `${c} ${eur(v, true)}`).join(" · ") || "—"),
        h("dt", {}, "Carte non détaillée"), h("dd", {}, r.provisoires.map(([p, v]) => `${moisLong(p)} : ${eur(v, true)} (provisoire)`).join(" · ") || "—"),
        h("dt", {}, "Saisies du téléphone"), h("dd", {}, (r.mobile_retrouvees.length ? `${r.mobile_retrouvees.length} retrouvée(s) dans le relevé, remplacée(s) par la ligne de la banque` : "aucune retrouvée")
          + (r.mobile_deduit_encours ? ` · ${eur(r.mobile_deduit_encours, true)} déduits de l'encours carte estimé` : ""))),
      h("button", { class: "btn primaire", onclick: lancerImport }, `Importer ${r.ajoutees} opération(s)`)));
  } catch (e) { zone.replaceChildren(h("p", { class: "note" }, "Fichier refusé : " + e.message)); }
}
async function lancerImport() {
  try {
    const buf = await fichierEnAttente.arrayBuffer();
    const r = await post("/api/import", buf, true, { "X-Filename": fichierEnAttente.name });
    $("#apercu-import").replaceChildren(h("p", { class: "note" }, `Import terminé : ${r.ajoutees} ajoutée(s), ${r.doublons} déjà connue(s), ${r.a_classer} à classer`
      + (r.mobile_retrouvees.length ? `, ${r.mobile_retrouvees.length} saisie(s) du téléphone remplacée(s) par le relevé.` : ".")));
    toast("Import terminé");
    await rafraichirMeta();
    await chargerTableau(true);
    if (r.a_classer) afficherVue("aclasser");
  } catch (e) { erreur(e); }
}
async function rendreTelephone(donnees) {
  const z = $("#telephone");
  let t = donnees;
  try { t ??= await api("/api/telephone"); } catch (e) { z.replaceChildren(h("p", { class: "note" }, e.message)); return; }
  const enfants = [];
  if (!t.url) {
    enfants.push(h("p", { class: "note" }, "Tailscale n'est pas encore installé ou connecté sur ce PC : l'adresse du téléphone apparaîtra ici ensuite."));
  } else {
    enfants.push(h("p", {}, "Adresse : ", h("code", {}, t.url)));
    if (t.code) {
      const qr = h("div", { class: "qr" });
      if (t.qr) qr.innerHTML = t.qr;
      enfants.push(h("div", { class: "appairage" }, qr, h("div", {},
        h("p", {}, "Scanne ce QR code avec le téléphone (Tailscale actif), ou ouvre l'adresse et tape le code :"),
        h("p", { class: "code-tel" }, t.code), h("p", { class: "note" }, "Valable 10 minutes, une seule fois."))));
    }
    enfants.push(h("button", { class: "btn", onclick: async () => { try { rendreTelephone(await post("/api/telephone", {})); } catch (e) { erreur(e); } } },
      t.appareils.length ? "Associer un autre téléphone" : "Associer un téléphone"));
  }
  if (t.appareils.length) enfants.push(h("h3", {}, "Appareils associés"), h("ul", { class: "liste" }, ...t.appareils.map((a) => h("li", {},
    h("span", { class: "g" }, a.nom, h("small", {}, `associé le ${dateFr(a.cree.slice(0, 10))}` + (a.vu ? ` · vu le ${dateFr(a.vu.slice(0, 10))} à ${a.vu.slice(11, 16)}` : ""))),
    h("button", { class: "btn", onclick: async () => { if (!confirm(`Retirer l'accès de « ${a.nom} » ?`)) return; try { rendreTelephone(await post("/api/telephone", { oublier: a.id })); } catch (e) { erreur(e); } } }, "Retirer")))));
  if (t.saisies.length) enfants.push(h("h3", {}, `Saisies récentes · ${t.en_attente} en attente du relevé` + (t.non_retrouvees ? ` · ${t.non_retrouvees} absente(s) du relevé` : "")),
    h("ul", { class: "liste" }, ...t.saisies.map((x) => h("li", {},
      h("span", { class: "g" }, x.libelle, h("small", {}, `${dateFr(x.date)} · ${x.categorie} · ${x.compte}` + ({ en_attente: " · attend le relevé", non_retrouvee: " · absente du relevé", definitive: "" }[x.etat]))),
      h("span", { class: "d" }, eur(x.montant, true))))));
  z.replaceChildren(...enfants);
}
function rendreImport() {
  rendreTelephone();
  const M = etat.meta;
  if (!M.imports.length) $("#tuto-import").open = true;
  const sel = $("#form-solde select[name=compte]");
  sel.replaceChildren(...M.comptes.map((c) => h("option", {}, c)));
  $("#soldes").replaceChildren(...M.soldes_recents.map((x) => h("li", {}, h("span", { class: "g" }, x.compte, h("small", {}, `au ${dateFr(x.date)} · ${x.source}`)), h("span", { class: "d" }, eur(x.solde, true)))));
  $("#imports").replaceChildren(...(M.imports.length ? M.imports.map((x) => h("li", {}, h("span", { class: "g" }, x.fichier, h("small", {}, `${x.quand.replace("T", " ")} · ${x.periode}`)),
    h("span", { class: "d" }, `+${x.ajoutees} · ${x.a_classer} à classer`))) : [h("li", {}, h("span", { class: "g muet" }, "Aucun import pour l'instant"))]));
}

/* ---------- vue simulateur ---------- */
const sim = { base: null, dep: {}, rev: {}, scolMontant: 0, scolFin: "", cible: "" };
const EXCLUS_BUDGET = ["Carte – non détaillé", "À classer"];
const estJobEte = (c) => /job d'été|salaire/i.test(c);

function simDefauts(b) {
  sim.dep = Object.fromEntries(b.categories.map((c) => [c.categorie, Math.round(c.moyenne)]));
  sim.rev = Object.fromEntries(b.revenus.map((r) => [r.categorie, estJobEte(r.categorie) ? 0 : Math.round(r.moyenne)]));
}
function simSauver() {
  try { localStorage.setItem("fin-sim", JSON.stringify({ dep: sim.dep, rev: sim.rev, base: sim.base.jour })); } catch { /* rien */ }
}
function simCharger(b) {
  simDefauts(b);
  try {
    const s = JSON.parse(localStorage.getItem("fin-sim") || "null");
    if (s && s.base === b.jour) {   // scénario gardé tant qu'aucun nouvel import n'a changé les moyennes
      for (const k in s.dep) if (k in sim.dep) sim.dep[k] = s.dep[k];
      for (const k in s.rev) if (k in sim.rev) sim.rev[k] = s.rev[k];
    }
  } catch { /* rien */ }
}
const simRef = () => sim.base.categories.reduce((a, c) => a + Math.round(c.moyenne), 0);   // moyennes arrondies comme les curseurs
const somme = (o) => Object.values(o).reduce((a, v) => a + (+v || 0), 0);

function projeter(rev, dep) {
  const b = sim.base, pts = [];
  let D = b.disponible, m = b.mois_courant;
  const fin = [sim.cible, moisAjout(b.mois_courant, 12)].sort().pop();
  for (let i = 0; m <= fin; i++, m = moisAjout(m, 1)) {
    const f = i === 0 ? b.reste_mois : 1;
    D += f * (rev - dep);
    const scol = m <= sim.scolFin && !(i === 0 && b.scolarite.deja_payee_ce_mois);
    if (scol) D -= sim.scolMontant;
    D -= (b.mensualites_pret || {})[m] || 0;   // mensualités de prêt (échéanciers de l'onglet Prêts)
    pts.push({ mois: m, v: Math.round(D), f });
  }
  return pts;
}
function moisAjout(m, n) { const [y, mm] = m.split("-").map(Number); const t = y * 12 + mm - 1 + n; return `${Math.floor(t / 12)}-${String(t % 12 + 1).padStart(2, "0")}`; }
const premierNegatif = (pts) => pts.find((p) => p.v < 0);
const auMois = (pts, m) => pts.find((p) => p.mois === m);
function moisEquivalents(jusqua) {   // nombre de « mois pleins » de dépenses jusqu'à la cible incluse
  return projeter(0, 0).filter((p) => p.mois <= jusqua).reduce((a, p) => a + p.f, 0);
}

/* point le plus bas jusqu'à la cible, et économie mensuelle manquante pour qu'il reste au-dessus du coussin */
function plancher(rev, dep) {
  const pts = projeter(rev, dep).filter((p) => p.mois <= sim.cible);
  const bas = pts.reduce((a, p) => (p.v < a.v ? p : a), pts[0]);
  const manque = Math.max(0, ...pts.map((p) => (sim.base.coussin - p.v) / moisEquivalents(p.mois)));
  return { bas, manque };
}

function rendreSimulateur() {
  const b = sim.base;
  $("#sim-note").textContent = (b.mois_pris.length
    ? `Moyennes calculées sur ${b.mois_pris.length} mois (${moisLong(b.mois_pris[0])} → ${moisLong(b.mois_pris[b.mois_pris.length - 1])}). `
    : "Pas encore de mois complet importé : les moyennes sont à zéro. ")
    + `Départ : ${eur(b.disponible)} disponibles au ${dateFr(b.jour)}. Rien n'est enregistré tant que tu ne cliques pas sur « Appliquer comme budgets ».`;
  $("#sim-scol-montant").value = sim.scolMontant;
  $("#sim-scol-fin").value = sim.scolFin;
  $("#sim-cible-mois").value = sim.cible;
  const mp = Object.entries(b.mensualites_pret || {}).filter(([m]) => m <= sim.cible);
  $("#sim-prets").hidden = !mp.length;
  if (mp.length) $("#sim-prets").textContent = `Prêts : ${mp.length} mensualité(s) d'ici fin ${moisLong(sim.cible)} (${eur(mp.reduce((a, [, v]) => a + v, 0))}), `
    + `dès ${moisLong(mp[0][0])}, déduites de la projection. Détail dans l'onglet Prêts.`;

  // dépenses
  const lignes = b.categories.map((c) => {
    const max = Math.max(50, Math.ceil(Math.max(c.moyenne, c.budget || 0, c.max) * 1.2 / 10) * 10);
    const curseur = h("input", { type: "range", min: 0, max, step: 5, value: sim.dep[c.categorie], "aria-label": c.categorie });
    const champ = h("input", { type: "number", min: 0, step: 1, value: sim.dep[c.categorie], "aria-label": c.categorie + " (€)" });
    const ecart = h("span", { class: "ecart" });
    const majEcart = () => {
      const e = sim.dep[c.categorie] - c.moyenne;
      ecart.textContent = Math.abs(e) < 1 ? "" : eurSigne(e);
      ecart.className = "ecart " + (e < -0.5 ? "pos" : e > 0.5 ? "neg" : "");
    };
    const maj = (v) => { sim.dep[c.categorie] = Math.max(0, Math.round(+v || 0)); curseur.value = sim.dep[c.categorie]; champ.value = sim.dep[c.categorie]; majEcart(); simCalculer(); simSauver(); };
    curseur.addEventListener("input", () => maj(curseur.value));
    champ.addEventListener("change", () => maj(champ.value));
    majEcart();
    return h("div", { class: "sim-ligne" },
      h("span", { class: "nom", title: c.categorie }, c.categorie),
      curseur, champ,
      h("span", { class: "ref" }, `moy. ${eur(c.moyenne)}` + (c.budget ? ` · budget ${eur(c.budget)}` : ""), h("br"), ecart));
  });
  const totalDep = h("span", { class: "m" }), totalEcart = h("span", { class: "ref" });
  lignes.push(h("div", { class: "sim-ligne total" }, h("span", {}, "Train de vie"), h("span", {}), totalDep, totalEcart));
  sim.majTotalDep = () => {
    const t = somme(sim.dep), e = t - simRef();
    totalDep.textContent = eur(t);
    totalEcart.textContent = `moy. ${eur(b.train_de_vie)}` + (e ? ` · ${eurSigne(e)}` : "");
  };
  $("#sim-depenses").replaceChildren(...lignes);

  // revenus
  $("#sim-revenus").replaceChildren(...b.revenus.flatMap((r) => {
    const champ = h("input", { type: "number", min: 0, step: 1, value: sim.rev[r.categorie] });
    champ.addEventListener("change", () => { sim.rev[r.categorie] = Math.max(0, +champ.value || 0); simCalculer(); simSauver(); });
    return [h("label", {}, r.categorie, h("small", {}, `moyenne ${eur(r.moyenne)}` + (estJobEte(r.categorie) ? " · mis à 0 hors été" : ""))), champ];
  }));
  simCalculer();
}

function simCalculer() {
  const b = sim.base;
  sim.majTotalDep?.();
  const rev = somme(sim.rev), dep = somme(sim.dep);
  const actuel = projeter(rev, b.train_de_vie), scenario = projeter(rev, dep);
  const zA = premierNegatif(actuel), zS = premierNegatif(scenario);
  const cibleS = auMois(scenario, sim.cible);
  const solde = rev - dep, economie = simRef() - dep;
  const { bas, manque } = plancher(rev, dep);

  // verdict
  let niveau, texte;
  if (bas.v >= b.coussin) {
    niveau = "good";
    texte = `Avec ce plan, tu tiens jusqu'à fin ${moisLong(sim.cible)} sans descendre sous ${eur(b.coussin)} (point bas : ${eur(bas.v)} fin ${moisLong(bas.mois)}).`
      + (solde >= 0 ? " Et ton train de vie est couvert par tes revenus : tu ne perds plus d'argent." : ` Ton train de vie dépasse encore tes revenus de ${eur(-solde)}/mois.`);
  } else {
    niveau = "critical";
    texte = `Il manque environ ${eur(Math.ceil(manque / 5) * 5)}/mois d'économies supplémentaires pour garder au moins ${eur(b.coussin)} jusqu'à fin ${moisLong(sim.cible)}`
      + (zS ? ` : à ce rythme, le disponible passe sous zéro fin ${moisLong(zS.mois)}.` : ` (point bas : ${eur(bas.v)} fin ${moisLong(bas.mois)}).`);
  }
  $("#sim-verdict").replaceChildren(pastille(niveau), h("span", {}, texte));

  const kpi2 = (lib, val, det, bon) => h("div", { class: "sim-kpi" }, h("div", { class: "lib" }, lib),
    h("div", { class: "val" + (bon === undefined ? "" : bon ? " pos" : " neg") }, val), h("div", { class: "det" }, det));
  $("#sim-kpis").replaceChildren(
    kpi2("Solde mensuel (hors scolarité)", eurSigne(solde), `revenus ${eur(rev)} − train de vie ${eur(dep)}`, solde >= 0),
    kpi2("Économie par rapport à aujourd'hui", eurSigne(economie) + "/mois", economie ? `soit ${eurSigne(economie * 12)} sur 12 mois` : "curseurs à leur moyenne", economie ? economie > 0 : undefined),
    kpi2("Disponible à zéro", zS ? `fin ${moisCourt(zS.mois)}` : "jamais", zA ? `sans changement : fin ${moisLong(zA.mois)}` : "sans changement : jamais", !zS),
    kpi2(`Point bas d'ici fin ${moisCourt(sim.cible)}`, eur(bas.v), `fin ${moisLong(bas.mois)} · fin ${moisCourt(sim.cible)} : ${eur(cibleS?.v)}`, bas.v >= b.coussin));

  graphProjection($("#sim-graph"), scenario, actuel);
}

function graphProjection(el, scen, act) {
  const W = 560, H = 240, m = { g: 46, d: 12, h: 12, b: 26 };
  const vals = [...scen, ...act].map((p) => p.v).concat([0, sim.base.coussin, sim.base.disponible]);
  const ticks = graduations(Math.min(...vals), Math.max(...vals), 5);
  const lo = ticks[0], hi = ticks[ticks.length - 1];
  const y = (v) => m.h + (H - m.h - m.b) * (1 - (v - lo) / (hi - lo));
  const pts = [{ mois: "départ", v: sim.base.disponible }];
  const x = (i) => m.g + i * (W - m.g - m.d) / scen.length;
  const svg = s("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": "Projection de l'argent disponible" });
  const g = s("g", { class: "grille" });
  ticks.forEach((t) => { g.append(s("line", { x1: m.g, x2: W - m.d, y1: y(t), y2: y(t) }));
    svg.append(s("text", { x: m.g - 6, y: y(t) + 4, "text-anchor": "end" }, etiquetteAxe(t))); });
  svg.append(g);
  // zone sous zéro
  svg.append(s("rect", { x: m.g, y: y(0), width: W - m.g - m.d, height: Math.max(0, y(lo) - y(0)), fill: css("--critique"), opacity: 0.07 }));
  svg.append(s("line", { class: "base", x1: m.g, x2: W - m.d, y1: y(0), y2: y(0), "stroke-width": 1.5 }));
  // date cible
  const iC = scen.findIndex((p) => p.mois === sim.cible);
  if (iC >= 0) {
    svg.append(s("line", { x1: x(iC + 1), x2: x(iC + 1), y1: m.h, y2: H - m.b, stroke: css("--encre-2"), "stroke-dasharray": "4 4" }));
    svg.append(s("text", { x: x(iC + 1) - 4, y: m.h + 10, "text-anchor": "end", style: `fill:${css("--encre-2")}` }, "cible"));
  }
  const pas = Math.ceil(scen.length / 6);
  scen.forEach((p, i) => { if (i % pas === 0) svg.append(s("text", { x: x(i + 1), y: H - 8, "text-anchor": "middle" }, moisCourt(p.mois))); });
  const chemin = (serie) => [sim.base.disponible, ...serie.map((p) => p.v)].map((v, i) => `${i ? "L" : "M"}${x(i)},${y(v)}`).join("");
  svg.append(s("path", { d: chemin(act), fill: "none", stroke: css("--muet"), "stroke-width": 2, "stroke-dasharray": "2 4", "stroke-linecap": "round" }));
  svg.append(s("path", { d: chemin(scen), fill: "none", stroke: css("--serie-1"), "stroke-width": 2.5, "stroke-linejoin": "round", "stroke-linecap": "round" }));
  const reticule = s("line", { y1: m.h, y2: H - m.b, stroke: css("--axe"), visibility: "hidden" });
  const point = s("circle", { r: 4, fill: css("--serie-1"), stroke: css("--surface"), "stroke-width": 2, visibility: "hidden" });
  svg.append(reticule, point);
  const zone = s("rect", { x: m.g, y: 0, width: W - m.g - m.d, height: H, fill: "transparent" });
  zone.addEventListener("pointermove", (ev) => {
    const r = svg.getBoundingClientRect();
    const i = Math.max(1, Math.min(scen.length, Math.round(((ev.clientX - r.left) * W / r.width - m.g) / ((W - m.g - m.d) / scen.length))));
    const p = scen[i - 1], a = act[i - 1];
    reticule.setAttribute("x1", x(i)); reticule.setAttribute("x2", x(i)); reticule.setAttribute("visibility", "visible");
    point.setAttribute("cx", x(i)); point.setAttribute("cy", y(p.v)); point.setAttribute("visibility", "visible");
    montrerBulle(ev, `fin ${moisLong(p.mois)}`, [["Ton scénario", eur(p.v), css("--serie-1")], ["Sans changement", eur(a.v), css("--muet")],
      ["Différence", eurSigne(p.v - a.v)]]);
  });
  zone.addEventListener("pointerleave", () => { cacherBulle(); reticule.setAttribute("visibility", "hidden"); point.setAttribute("visibility", "hidden"); });
  svg.append(zone);
  el.replaceChildren(svg, h("div", { class: "legende" },
    h("span", {}, h("i", { class: "ligne", style: `background:${css("--serie-1")}` }), "Ton scénario"),
    h("span", {}, h("i", { class: "trait" }), "Sans changement"),
    h("span", {}, h("i", { style: `background:${css("--critique")};opacity:.25` }), "Découvert")));
}

/* réduit proportionnellement les catégories compressibles pour atteindre un train de vie cible */
function simViser(trainDeVieCible) {
  const b = sim.base;
  const fixes = b.categories.filter((c) => c.fixe);
  const fixe = fixes.reduce((a, c) => a + sim.dep[c.categorie], 0);
  const comp = b.categories.filter((c) => !c.fixe);
  const base = comp.reduce((a, c) => a + c.moyenne, 0);
  const k = Math.max(0, Math.min(1, (trainDeVieCible - fixe) / base));
  if (trainDeVieCible - fixe < base * 0.3)
    toast(trainDeVieCible <= fixe ? "Objectif impossible en ne réduisant que les dépenses : il faut aussi jouer sur les revenus ou la scolarité."
      : `Objectif très dur : il faudrait ramener le train de vie à ${eur(Math.max(0, trainDeVieCible))}/mois.`);
  comp.forEach((c) => (sim.dep[c.categorie] = Math.floor(c.moyenne * k / 5) * 5));
  simSauver(); rendreSimulateur();
}

async function chargerSimulateur() {
  sim.base = await api("/api/simulation");
  const b = sim.base;
  sim.scolMontant = b.scolarite.mensualite; sim.scolFin = b.scolarite.derniere; sim.cible = b.date_cible;
  simCharger(b);
  rendreSimulateur();
}
$("#sim-moyennes").addEventListener("click", () => { simDefauts(sim.base); simSauver(); rendreSimulateur(); });
$("#sim-budgets").addEventListener("click", () => {
  sim.base.categories.forEach((c) => { if (c.budget !== null) sim.dep[c.categorie] = Math.round(c.budget); else if (EXCLUS_BUDGET.includes(c.categorie)) sim.dep[c.categorie] = 0; });
  simSauver(); rendreSimulateur();
});
$("#sim-equilibre").addEventListener("click", () => simViser(somme(sim.rev)));
$("#sim-cible").addEventListener("click", () => {
  const b = sim.base, rev = somme(sim.rev);
  // train de vie maximal qui garde le coussin chaque mois jusqu'à la date cible
  const plafond = Math.min(...projeter(rev, 0).filter((p) => p.mois <= sim.cible)
    .map((p) => (p.v - b.coussin) / moisEquivalents(p.mois)));
  simViser(plafond);
});
const paramSim = (id, cle, prop, num) => $(id).addEventListener("change", async (e) => {
  const v = e.target.value; if (!v) return;
  sim[prop] = num ? +v : v; simCalculer();
  try { await post("/api/param", { cle, valeur: v }); } catch (err) { erreur(err); }
});
paramSim("#sim-scol-montant", "scolarite_mensualite", "scolMontant", true);
paramSim("#sim-scol-fin", "scolarite_derniere", "scolFin", false);
paramSim("#sim-cible-mois", "date_cible", "cible", false);
$("#sim-appliquer").addEventListener("click", async () => {
  const budgets = Object.fromEntries(Object.entries(sim.dep).filter(([c]) => !EXCLUS_BUDGET.includes(c)));
  const total = somme(budgets);
  if (!confirm(`Remplacer tes budgets par ce scénario ?\nNouveau budget total hors scolarité : ${eur(total)}/mois.`)) return;
  try {
    await post("/api/budgets", { budgets });
    toast(`Budgets mis à jour : ${eur(total)}/mois`);
    await rafraichirMeta(); etat.dash = null;
    sim.base = await api("/api/simulation"); rendreSimulateur();
  } catch (e) { erreur(e); }
});

/* ---------- vue prêts ---------- */
const PHASES = { "à venir": "warning", "différé": "warning", "remboursement": "good", "en cours": "good", "remboursé": "good" };
const fmtTaux = new Intl.NumberFormat("fr-FR", { minimumFractionDigits: 2, maximumFractionDigits: 3 });
const LIB_EV = { deblocage: "Déblocage", differe: "Différé", echeance: "Échéance" };

async function rendrePrets() {
  const d = await api("/api/prets");
  const L = d.prets;
  $("#prets-note").textContent = L.length
    ? `Situation au ${dateFr(d.jour)}. La dette compte le capital restant dû et les intérêts courus pas encore ajoutés au capital ; elle remplace le « prêt reçu » dans le patrimoine net.`
    : "Aucun prêt enregistré. Ajoute ton prêt ci-dessous : sa dette entre dans le patrimoine net, ses mensualités dans le simulateur, et seuls ses intérêts comptent comme dépense.";
  const fut = Object.entries(d.mensualites);
  const an = fut.filter(([m]) => m <= moisAjout(d.jour.slice(0, 7), 12)).reduce((a, [, v]) => a + v, 0);
  $("#prets-kpis").replaceChildren(...(L.length ? [
    kpi("Dette totale", eur(d.dette_totale), h("div", { class: "det" }, `${L.length} prêt(s)`)),
    kpi("Prochaine mensualité", fut.length ? eur(fut[0][1], true) : "—", h("div", { class: "det" }, fut.length ? moisLong(fut[0][0]) : "plus rien à payer")),
    kpi("À payer sur 12 mois", eur(an), h("div", { class: "det" }, fut.length ? `dernière mensualité : ${moisLong(fut[fut.length - 1][0])}` : "")),
    kpi("Coût total des intérêts", eur(L.reduce((a, p) => a + p.interets_total, 0)), h("div", { class: "det" }, "sur toute la durée des prêts")),
  ] : []));
  $("#prets-liste").replaceChildren(...L.map(cartePret));
}

function cartePret(p) {
  const rembourse = Math.max(0, p.emprunte - p.crd);
  const ratio = p.emprunte ? Math.min(1, rembourse / p.emprunte) : 0;
  const chiffre = (lib, val, det) => h("div", {}, h("div", { class: "lib" }, lib), h("div", { class: "val" }, val), det ? h("div", { class: "det" }, det) : null);
  const pr = p.prochaine;
  const motif = h("input", { value: p.motif || "", placeholder: "libellé des mensualités sur le relevé", "aria-label": "Libellé bancaire des mensualités" });
  const enregistrer = h("button", { class: "btn", onclick: async () => {
    try { const r = await post("/api/pret", { id: p.id, motif: motif.value }); toast(`Libellé enregistré · ${r.reclassees} opération(s) reclassée(s)`); etat.dash = null; rendrePrets(); } catch (e) { erreur(e); }
  } }, "Enregistrer");
  const supprimer = h("button", { class: "btn", onclick: async () => {
    if (!confirm(`Supprimer « ${p.nom} » et son échéancier ? (une sauvegarde de la base est faite avant)`)) return;
    try { await post("/api/pret", { supprimer: p.id }); toast("Prêt supprimé"); etat.dash = null; rendrePrets(); } catch (e) { erreur(e); }
  } }, "Supprimer");
  let marque = false;
  const lignes = p.echeancier.map((x) => {
    const passe = x.date <= new Date().toISOString().slice(0, 10);
    const cls = passe ? "passe" : !marque ? ((marque = true), "aujourdhui") : "";
    return h("tr", { class: cls },
      h("td", {}, dateFr(x.date)), h("td", {}, LIB_EV[x.evenement] || x.evenement),
      h("td", { class: "m" }, x.montant ? eur(x.montant, true) : "—"),
      h("td", { class: "m" }, x.capital ? eur(x.capital, true) : "—"),
      h("td", { class: "m" }, x.interets ? eur(x.interets, true) + (x.capitalise ? " *" : "") : "—"),
      h("td", { class: "m" }, eur(x.crd + x.courus, true)));
  });
  return h("article", { class: "carte pret" },
    h("div", { class: "pret-tete" },
      h("h2", {}, p.nom, p.preteur ? h("span", { class: "sous" }, ` · ${p.preteur}`) : null, p.taux !== null ? h("span", { class: "sous" }, ` · ${fmtTaux.format(p.taux)} %`) : null),
      h("span", { class: "alerte" }, pastille(PHASES[p.phase] || "warning"), p.phase === "différé" && p.premiere_mensualite
        ? `Différé jusqu'au ${dateFr(p.premiere_mensualite)}` : p.phase[0].toUpperCase() + p.phase.slice(1))),
    h("div", { class: "pret-chiffres" },
      chiffre("Dette aujourd'hui", eur(p.dette, true), p.courus ? `dont ${eur(p.courus, true)} d'intérêts courus` : null),
      chiffre("Prochaine échéance", pr ? eur(pr.montant, true) : "—", pr ? `le ${dateFr(pr.date)}` : "aucune"),
      chiffre("Mensualités restantes", String(p.mensualites_restantes),
        p.premiere_mensualite ? `${eur(p.mensualite, true)} du ${dateFr(p.premiere_mensualite)} au ${dateFr(p.derniere_mensualite)}` : null),
      chiffre("Reste à payer", eur(p.reste_a_payer), `dont intérêts : ${eur(p.interets_total)} sur toute la durée`),
      h("div", {}, h("div", { class: "lib" }, "Capital remboursé"), h("div", { class: "pret-barre" }, h("span", { style: `width:${ratio * 100}%` })),
        h("div", { class: "det" }, `${eur(rembourse)} sur ${eur(p.emprunte)} emprunté`))),
    h("div", { class: "graph" }, graphDette(p)),
    h("div", { class: "pret-outils" }, motif, enregistrer, supprimer,
      h("span", { class: "sous" }, "Les opérations dont le libellé contient ce texte sont classées « Remboursement de prêt » : la mensualité n'est pas comptée comme une dépense, seuls ses intérêts le sont.")),
    h("details", {}, h("summary", {}, `Échéancier complet (${p.echeancier.length} lignes)`),
      h("div", { class: "table-wrap" }, h("table", { class: "table" },
        h("thead", {}, h("tr", {}, h("th", {}, "Date"), h("th", {}, "Événement"), h("th", { class: "m" }, "Montant"),
          h("th", { class: "m" }, "Capital"), h("th", { class: "m" }, "Intérêts (* capitalisés)"), h("th", { class: "m" }, "Dette après"))),
        h("tbody", {}, lignes)))));
}

function graphDette(p) {
  const pts = p.echeancier.map((x) => ({ t: Date.parse(x.date), v: x.crd + x.courus, d: x.date }));
  if (pts.length < 2) return h("p", { class: "sous" }, "Échéancier trop court pour un graphique.");
  const W = 1200, H = 240, m = { g: 46, d: 12, h: 12, b: 26 };
  const t0 = pts[0].t, t1 = pts[pts.length - 1].t, auj = Date.now();
  const ticks = graduations(0, Math.max(...pts.map((q) => q.v)), 4);
  const hi = ticks[ticks.length - 1];
  const x = (t) => m.g + (W - m.g - m.d) * (t - t0) / (t1 - t0 || 1);
  const y = (v) => m.h + (H - m.h - m.b) * (1 - v / hi);
  const svg = s("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": `Évolution de la dette : ${p.nom}` });
  const g = s("g", { class: "grille" });
  ticks.forEach((tk) => { g.append(s("line", { x1: m.g, x2: W - m.d, y1: y(tk), y2: y(tk) }));
    svg.append(s("text", { x: m.g - 6, y: y(tk) + 4, "text-anchor": "end" }, etiquetteAxe(tk))); });
  svg.append(g);
  const a0 = new Date(t0).getFullYear(), a1 = new Date(t1).getFullYear(), pasA = Math.max(1, Math.ceil((a1 - a0 + 1) / 8));
  for (let a = a0 + 1; a <= a1; a += pasA) svg.append(s("text", { x: x(Date.UTC(a, 0, 1)), y: H - 8, "text-anchor": "middle" }, String(a)));
  let d = `M${x(pts[0].t)},${y(0)}`;
  pts.forEach((q, i) => { if (i) d += `H${x(q.t)}`; d += `V${y(q.v)}`; });
  svg.append(s("path", { d, fill: "none", stroke: css("--serie-1"), "stroke-width": 2.5, "stroke-linejoin": "round" }));
  if (auj > t0 && auj < t1) {
    svg.append(s("line", { x1: x(auj), x2: x(auj), y1: m.h, y2: H - m.b, stroke: css("--encre-2"), "stroke-dasharray": "4 4" }));
    svg.append(s("text", { x: x(auj) - 5, y: m.h + 10, "text-anchor": "end", style: `fill:${css("--encre-2")}` }, "aujourd'hui"));
  }
  if (p.premiere_mensualite) {
    const tp = Date.parse(p.premiere_mensualite);
    svg.append(s("line", { x1: x(tp), x2: x(tp), y1: m.h, y2: H - m.b, stroke: css("--serie-2"), "stroke-dasharray": "2 3" }));
    svg.append(s("text", { x: x(tp) + 5, y: m.h + 10, style: `fill:${css("--serie-2")}` }, "1re mensualité"));
  }
  const point = s("circle", { r: 4, fill: css("--serie-1"), stroke: css("--surface"), "stroke-width": 2, visibility: "hidden" });
  svg.append(point);
  const zone = s("rect", { x: m.g, y: 0, width: W - m.g - m.d, height: H, fill: "transparent" });
  zone.addEventListener("pointermove", (ev) => {
    const r = svg.getBoundingClientRect();
    const t = t0 + ((ev.clientX - r.left) * W / r.width - m.g) / (W - m.g - m.d) * (t1 - t0);
    let q = pts[0];
    for (const z of pts) if (z.t <= t) q = z;
    point.setAttribute("cx", x(Math.max(t0, Math.min(t1, t)))); point.setAttribute("cy", y(q.v)); point.setAttribute("visibility", "visible");
    montrerBulle(ev, `au ${dateFr(q.d)}`, [["Dette", eur(q.v, true), css("--serie-1")]]);
  });
  zone.addEventListener("pointerleave", () => { cacherBulle(); point.setAttribute("visibility", "hidden"); });
  svg.append(zone);
  return svg;
}

$("#form-pret").addEventListener("submit", async (e) => {
  e.preventDefault();
  try {
    await post("/api/pret", Object.fromEntries(new FormData(e.target)));
    e.target.reset(); toast("Prêt ajouté"); etat.dash = null; rendrePrets();
  } catch (err) { erreur(err); }
});
$("#form-pret-csv").addEventListener("submit", async (e) => {
  e.preventDefault();
  const f = new FormData(e.target), fichier = f.get("fichier");
  f.delete("fichier");
  try {
    await post("/api/pret", { ...Object.fromEntries(f), csv: await fichier.text() });
    e.target.reset(); toast("Échéancier importé"); etat.dash = null; rendrePrets();
  } catch (err) { erreur(err); }
});
$("#pret-modele").addEventListener("click", async (e) => {
  e.preventDefault();
  try {
    const { csv } = await api("/api/pret-modele");
    const a = h("a", { href: URL.createObjectURL(new Blob(["﻿" + csv], { type: "text/csv" })), download: "modele-echeancier.csv" });
    document.body.append(a); a.click(); a.remove();
  } catch (err) { erreur(err); }
});

/* ---------- vue budgets (jauges) ---------- */
const COULEUR_NIVEAU = { good: "--bon", warning: "--attention", serious: "--serieux", critical: "--critique" };
function puce(niveau, texte) { return h("span", { class: `puce ${niveau}` }, pastille(niveau), texte); }

function jaugeDemi(dep, budget, attendu, niveau, partiel) {
  const W = 240, H = 140, cx = 120, cy = 120, R = 96, ep = 18;
  const max = Math.max(budget * 1.5, dep * 1.02);
  const ang = (v) => Math.PI * (1 - Math.min(v, max) / max);         // π (gauche) → 0 (droite)
  const pt = (a, r) => [cx + r * Math.cos(a), cy - r * Math.sin(a)];
  const arc = (v0, v1) => { const [x0, y0] = pt(ang(v0), R), [x1, y1] = pt(ang(v1), R); return `M${x0},${y0} A${R},${R} 0 0 1 ${x1},${y1}`; };
  const svg = s("svg", { viewBox: `0 0 ${W} ${H}`, class: "demi", role: "img", "aria-label": `${eur(dep)} dépensés sur ${eur(budget)}` });
  svg.append(s("path", { d: arc(0, max), fill: "none", stroke: css("--surface-2"), "stroke-width": ep, "stroke-linecap": "round" }));
  if (dep > 0) svg.append(s("path", { d: arc(0, dep), fill: "none", stroke: css(COULEUR_NIVEAU[niveau]), "stroke-width": ep, "stroke-linecap": "round" }));
  const repere = (v, cls, lib) => {
    const a = ang(v), [x0, y0] = pt(a, R - ep / 2 - 5), [x1, y1] = pt(a, R + ep / 2 + 5), [xt, yt] = pt(a, R + ep / 2 + 14);
    svg.append(s("line", { x1: x0, y1: y0, x2: x1, y2: y1, stroke: css("--encre"), "stroke-width": cls === "rythme" ? 1.5 : 2.5,
      "stroke-dasharray": cls === "rythme" ? "3 2" : null, "stroke-linecap": "round" }));
    if (lib) svg.append(s("text", { x: xt, y: yt + 3, "text-anchor": a > Math.PI / 2 ? "end" : "start", class: "rep" }, lib));
  };
  repere(budget, "budget", "budget");
  if (partiel) repere(attendu, "rythme", null);
  return svg;
}

function jaugeBarre(dep, budget, attendu, niveau, partiel, simple = false) {
  const max = simple ? budget : Math.max(budget * 1.5, dep * 1.02);
  const pc = (v) => `${Math.min(100, v / max * 100)}%`;
  return h("div", { class: "jauge", role: "img", "aria-label": `${eur(dep)} sur ${eur(budget)}` },
    h("span", { class: "rempli", style: `width:${pc(dep)};background:${css(COULEUR_NIVEAU[niveau])}` }),
    simple ? null : h("em", { class: "budget", style: `left:${pc(budget)}`, title: `budget ${eur(budget)}` }),
    partiel ? h("em", { class: "rythme", style: `left:${pc(attendu)}`, title: `rythme attendu à ce jour : ${eur(attendu)}` }) : null);
}

function histoCases(hist) {
  return h("div", { class: "histo" }, ...hist.map((x) => h("span", {
    class: "case " + (x.partiel ? "partiel" : x.ok ? "ok" : "ko"),
    title: `${moisLong(x.mois)} : ${eur(x.depense)}` + (x.partiel ? " (en cours)" : x.ok ? " · tenu" : " · dépassé"),
  }, x.partiel ? "…" : x.ok ? "✓" : "✕")));
}

async function rendreJauges() {
  const d = await api("/api/jauges" + (etat.mois ? "?mois=" + etat.mois : ""));
  const partiel = d.avancement < 1, T = d.total;
  $("#j-note").textContent = (partiel ? `Mois en cours : données au ${dateFr(d.jour)} (${Math.round(d.avancement * 100)} % du mois écoulé). Le trait pointillé indique où tu devrais en être à ce jour. ` : `${moisLong(d.mois)} terminé. `)
    + (d.provisoire ? `Dont ${eur(d.provisoire)} d'achats carte estimés (détail au prochain relevé). ` : "")
    + "Les cases ✓/✕ comparent les 6 derniers mois aux budgets actuels.";
  $("#j-note").classList.toggle("alerte-note", d.provisoire > 0);
  if (d.provisoire > 0) $("#j-note").prepend(h("b", {}, "⚠ Une partie des achats carte n'est pas encore détaillée : les postes payés par carte sont sous-estimés. "));
  const ecart = T.reste >= 0 ? `reste ${eur(T.reste)}` : `dépassé de ${eur(-T.reste)}`;
  $("#j-total").replaceChildren(
    h("h2", {}, `Train de vie — ${moisLong(d.mois)}`),
    h("p", { class: "sous" }, "Toutes dépenses hors scolarité, comparées au total de tes budgets."),
    h("div", { class: "demi-wrap" }, jaugeDemi(T.depense, T.budget, T.attendu, T.niveau, partiel),
      h("div", { class: "demi-centre" }, h("div", { class: "val" }, eur(T.depense)), h("div", { class: "det" }, `sur ${eur(T.budget)} · ${ecart}`))),
    h("div", { class: "centre" }, puce(T.niveau, T.libelle)));
  const serieTxt = T.serie ? `${T.serie} mois de suite sous le budget total` : "Budget total dépassé chacun des derniers mois complets";
  $("#j-synthese").replaceChildren(
    h("h2", {}, "Objectifs du mois"),
    h("div", { class: "grand" }, h("b", {}, `${d.tenus} / ${d.nb}`), " postes dans le budget"),
    jaugeBarre(d.tenus, d.nb, 0, d.tenus === d.nb ? "good" : d.tenus >= d.nb / 2 ? "warning" : "critical", false, true),
    h("h3", {}, "Budget total, 6 derniers mois"), histoCases(T.historique),
    h("p", { class: "sous" }, serieTxt + "."),
    h("h3", {}, "À surveiller"),
    h("ul", { class: "liste-simple" }, ...(d.lignes.filter((x) => x.niveau !== "good").slice(0, 3).map((x) =>
      h("li", {}, pastille(x.niveau), ` ${x.categorie} : ${eur(x.depense)} / ${eur(x.budget)}`))
      .concat(d.lignes.every((x) => x.niveau === "good") ? [h("li", {}, pastille("good"), " Tout est dans les clous.")] : []))));
  $("#j-cartes").replaceChildren(...d.lignes.map((x) => h("article", { class: "carte jauge-carte" },
    h("div", { class: "jc-tete" }, h("h2", { title: x.categorie }, x.categorie), puce(x.niveau, x.libelle)),
    h("div", { class: "jc-chiffres" }, h("span", { class: "val" }, eur(x.depense)), h("span", { class: "muet" }, ` / ${eur(x.budget)}`),
      h("span", { class: "jc-reste " + (x.reste < 0 ? "neg" : "") }, x.reste >= 0 ? `reste ${eur(x.reste)}` : `+${eur(-x.reste)}`)),
    jaugeBarre(x.depense, x.budget, x.attendu, x.niveau, partiel),
    h("div", { class: "jc-pied" }, histoCases(x.historique),
      h("span", { class: "muet" }, `tenu ${x.mois_tenus}/${x.mois_comptes}` + (x.serie >= 2 ? ` · série ${x.serie}` : ""))))));
  const sb = $("#j-sans-budget");
  sb.hidden = !d.sans_budget.length;
  sb.replaceChildren(h("h2", {}, "Dépenses sans budget"), h("p", { class: "sous" }, "Comptées dans le train de vie. « Carte – non détaillé » = estimation des achats carte pas encore détaillés."),
    h("ul", { class: "liste-simple" }, ...d.sans_budget.map((x) => h("li", {}, `${x.categorie} : ${eur(x.depense)}`))));
}

/* ---------- vue habitudes ---------- */
let filtreHabitude = "";
function miniBarres(vals) {
  const W = 72, H = 22, max = Math.max(1, ...vals), l = W / vals.length;
  const svg = s("svg", { viewBox: `0 0 ${W} ${H}`, width: W, height: H, "aria-hidden": "true" });
  vals.forEach((v, i) => { const hv = v > 0 ? Math.max(2, v / max * (H - 2)) : 0;
    if (hv) svg.append(s("path", { d: barreArrondie(i * l + 1, H - hv, l - 3, hv, 2), fill: css("--serie-2") })); });
  svg.append(s("line", { x1: 0, x2: W, y1: H - 0.5, y2: H - 0.5, stroke: css("--axe") }));
  return svg;
}
async function rendreHabitudes() {
  const d = await api("/api/habitudes");
  const C = d.coupes;
  $("#h-note").textContent = `Période analysée : ${moisLong(d.periode[0])} → ${moisLong(d.periode[d.periode.length - 1])} (mois complets).`;
  const abo = d.liste.filter((x) => x.type === "Abonnement");
  $("#h-kpis").replaceChildren(
    kpi("Dépenses récurrentes", eur(d.total_mensuel) + "/mois", h("div", { class: "det" }, `${d.liste.length} commerçants · ${eur(d.total_mensuel * 12)}/an`)),
    kpi("Dont abonnements", eur(abo.reduce((a, x) => a + x.mensuel, 0)) + "/mois", h("div", { class: "det" }, `${abo.length} abonnement(s)`)),
    kpi("Coupes suivies", String(C.liste.length), h("div", { class: "det" }, C.liste.length ? `${C.liste.filter((x) => x.etat === "Coupé").length} réellement coupée(s)` : "Clique « À couper » sur une ligne")),
    kpi("Économisé grâce aux coupes", eur(C.economie_totale), h("div", { class: "det" }, "Somme (avant − réel) sur les mois complets suivis")));

  const coupes = $("#h-coupes");
  coupes.hidden = !C.liste.length;
  const niv = { "Coupé": "good", "Réduit": "good", "Pas encore réduit": "critical", "En attente du premier mois": "warning" };
  coupes.replaceChildren(h("h2", {}, "Mes coupes"),
    h("p", { class: "sous" }, "Suivi à partir du mois qui suit ta décision. L'économie compare au coût moyen d'avant."),
    h("div", { class: "table-wrap" }, h("table", { class: "table" },
      h("thead", {}, h("tr", {}, h("th", {}, "Commerçant"), h("th", {}, "Depuis"), h("th", { class: "m" }, "Avant"),
        h("th", {}, "Mois suivis"), h("th", {}, "État"), h("th", { class: "m" }, "Économie"), h("th", {}))),
      h("tbody", {}, ...C.liste.map((c) => h("tr", {},
        h("td", {}, c.marchand, h("div", { class: "muet petit" }, c.categorie || "")),
        h("td", {}, moisLong(c.depuis)), h("td", { class: "m" }, eur(c.mensuel_avant) + "/mois"),
        h("td", {}, c.mois.length ? c.mois.map((x) => `${moisCourt(x.mois)} : ${eur(x.depense)}`).join(" · ") : (c.en_cours !== null ? `en cours : ${eur(c.en_cours)}` : "—")),
        h("td", {}, puce(niv[c.etat], c.etat)),
        h("td", { class: "m " + (c.economie > 0 ? "pos" : c.economie < 0 ? "neg" : "") }, eurSigne(c.economie)),
        h("td", {}, boutonCoupe(c.marchand, true))))))));

  const liste = d.liste.filter((x) => !filtreHabitude || x.type === filtreHabitude);
  $("#h-table").replaceChildren(
    h("thead", {}, h("tr", {}, h("th", {}, "Commerçant"), h("th", {}, "Type"), h("th", { class: "m" }, "Passages / mois"),
      h("th", { class: "m" }, "Panier moyen"), h("th", { class: "m" }, "€ / mois"), h("th", { class: "m" }, "€ / an"),
      h("th", {}, "6 mois"), h("th", {}))),
    h("tbody", {}, ...liste.map((x) => h("tr", {},
      h("td", {}, x.marchand, h("div", { class: "muet petit" }, x.categorie)),
      h("td", {}, x.type), h("td", { class: "m" }, String(x.passages_mois).replace(".", ",")),
      h("td", { class: "m" }, eur(x.panier, true)), h("td", { class: "m" }, h("b", {}, eur(x.mensuel))), h("td", { class: "m" }, eur(x.annuel)),
      h("td", { title: d.periode.map((m, i) => `${moisCourt(m)} : ${eur(x.par_mois[i])}`).join("\n") }, miniBarres(x.par_mois)),
      h("td", {}, boutonCoupe(x.marchand, x.coupe))))));
}
function boutonCoupe(marchand, dejaCoupe) {
  const b = h("button", { class: "btn petit" + (dejaCoupe ? "" : " primaire") }, dejaCoupe ? "Ne plus suivre" : "À couper");
  b.addEventListener("click", async () => {
    try {
      const r = await post("/api/coupe", { marchand, retirer: dejaCoupe });
      toast(dejaCoupe ? "Coupe retirée" : `Suivi à partir de ${moisLong(r.depuis)}`);
      rendreHabitudes();
    } catch (e) { erreur(e); }
  });
  return b;
}
document.querySelectorAll("#vue-habitudes [data-filtre]").forEach((b) => b.addEventListener("click", () => {
  filtreHabitude = b.dataset.filtre;
  document.querySelectorAll("#vue-habitudes [data-filtre]").forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
  rendreHabitudes().catch(erreur);
}));

/* ---------- vue rapports ---------- */
let rapportChoisi = null;
async function rendreRapports() {
  const { rapports } = await api("/api/rapports");
  if (!rapports.length) { $("#r-liste").replaceChildren(h("p", { class: "sous" }, "Aucun rapport pour l'instant.")); return; }
  if (!rapportChoisi || !rapports.some((r) => r.mois === rapportChoisi)) rapportChoisi = rapports[0].mois;
  $("#r-liste").replaceChildren(...rapports.map((r) => {
    const b = h("button", { class: "r-item", "aria-current": String(r.mois === rapportChoisi) },
      h("span", { class: "r-mois" }, pastille(r.niveau), " ", moisLong(r.mois), r.definitif ? null : h("small", { class: "badge-prov" }, "provisoire")),
      h("span", { class: "muet petit" }, `train de vie ${eur(r.train_de_vie)} / ${eur(r.budget)} · solde ${eurSigne(r.solde)}`));
    b.addEventListener("click", () => { rapportChoisi = r.mois; rendreRapports().catch(erreur); });
    return b;
  }));
  afficherRapport(await api("/api/rapport?mois=" + rapportChoisi));
}
function afficherRapport(R) {
  const r = R.resume, p = R.precedent;
  const comp = (v, ref, inverse) => {
    if (ref === null || ref === undefined) return null;
    const e = v - ref, bon = inverse ? e <= 0 : e >= 0;
    return h("div", { class: "det " + (Math.abs(e) < 1 ? "" : bon ? "pos" : "neg") }, `${eurSigne(e)} vs mois précédent`);
  };
  const section = (titre, ...c) => h("section", { class: "r-section" }, h("h3", {}, titre), ...c);
  const graph = h("div", { class: "graph" });
  const doc = $("#r-doc");
  doc.replaceChildren(
    h("div", { class: "entete-vue" },
      h("div", {}, h("h2", { class: "r-titre" }, `Rapport de ${moisLong(R.mois)}`),
        h("p", { class: "sous" }, `Généré le ${dateFr(R.genere.slice(0, 10))} à ${R.genere.slice(11, 16)} · `
          + (R.definitif ? "définitif" : `provisoire (${eur(R.provisoire)} d'achats carte estimés)`))),
      h("div", { class: "form-ligne no-print" },
        (() => { const b = h("button", { class: "btn" }, "Régénérer"); b.addEventListener("click", async () => { try { await post("/api/rapport", { mois: R.mois }); toast("Rapport régénéré"); rendreRapports(); } catch (e) { erreur(e); } }); return b; })(),
        (() => { const b = h("button", { class: "btn primaire" }, "Imprimer / PDF"); b.addEventListener("click", () => window.print()); return b; })())),
    h("div", { class: "kpis r-kpis" },
      kpi("Train de vie", eur(r.hors_scolarite), h("div", { class: "det" }, `budget ${eur(R.budget)} · `, puce(R.niveau, r.hors_scolarite <= R.budget ? "tenu" : `+${eur(r.hors_scolarite - R.budget)}`)), comp(r.hors_scolarite, p?.hors_scolarite, true)),
      kpi("Solde du mois", eurSigne(r.solde), h("div", { class: "det" }, `revenus ${eur(r.revenus)} − dépenses ${eur(r.depenses)}`), comp(r.solde, p?.solde)),
      kpi("Disponible", eur(R.bilan.disponible), h("div", { class: "det" }, `au ${dateFr(R.jour_bilan)} · compte courant ${eur(R.courant)}`)),
      kpi("Postes tenus", `${R.tenus} / ${R.nb_budgets}`, h("div", { class: "det" }, R.coupes ? `${eur(R.coupes)} économisés via les coupes` : "budgets par catégorie"))),
    h("div", { class: "grille-2" },
      section("Points forts", R.points_forts.length ? h("ul", { class: "liste-simple" }, ...R.points_forts.map((t) => h("li", {}, pastille("good"), " ", t)))
        : h("p", { class: "sous" }, "Pas de point fort marquant ce mois-ci.")),
      section("3 conseils pour le mois prochain", h("ol", { class: "conseils" }, ...R.conseils.map((t) => h("li", {}, t))))),
    R.defis?.length ? section("Défis du mois", h("div", { class: "r-defis" }, ...R.defis.map((x) => h("div", { class: "r-defi" },
      puce(x.niveau, x.statut), h("span", {}, x.libelle), h("span", { class: "muet m" }, x.mesure === "nombre" ? `${x.valeur} fois` : eur(x.valeur)))))) : null,
    section("Plan contre réalité", h("p", { class: "sous" }, "Train de vie de chaque mois face au budget total actuel."), graph),
    h("div", { class: "grille-2" },
      section("Budgets par poste", ...R.categories.map((c) => h("div", { class: "r-cat" },
        h("span", { class: "nom" }, c.categorie), jaugeBarre(c.depense, c.budget, 0, c.niveau, false),
        h("span", { class: "m" }, `${eur(c.depense)} / ${eur(c.budget)}`)))),
      h("div", {},
        section("Plus gros dérapages", R.derapages.length ? h("table", { class: "table" }, h("tbody", {}, ...R.derapages.map((x) => h("tr", {},
          h("td", {}, x.categorie), h("td", { class: "m neg" }, `+${eur(x.ecart)}`), h("td", { class: "m muet" }, `${x.achats} op. · ${eur(x.panier)} moy.`)))))
          : h("p", { class: "sous" }, "Aucun dépassement notable.")),
        section("Plus grosses dépenses", h("table", { class: "table" }, h("tbody", {}, ...R.top_depenses.map((t) => h("tr", {},
          h("td", {}, dateFr(t.date).slice(0, 5)), h("td", { class: "lib" }, t.libelle), h("td", { class: "m" }, eur(t.montant, true))))))),
        section("Habitudes les plus coûteuses", h("table", { class: "table" }, h("tbody", {}, ...R.habitudes.map((x) => h("tr", {},
          h("td", {}, x.marchand, x.coupe ? h("small", { class: "muet" }, " · suivie") : null), h("td", { class: "m" }, `${eur(x.mensuel)}/mois`), h("td", { class: "m muet" }, `${eur(x.annuel)}/an`)))))),
        R.scolarite.restantes ? section("Scolarité", h("p", {}, `${R.scolarite.restantes} mensualité(s) de ${eur(R.scolarite.mensualite)} restantes après ce mois, soit ${eur(R.scolarite.total)}.`)) : null)));
  graphMensuel(graph, R.plan, R.budget, R.mois);
}
$("#r-maj").addEventListener("click", async () => { try { await post("/api/rapport", {}); toast("Rapports mis à jour"); rendreRapports(); } catch (e) { erreur(e); } });

/* ---------- vue défis ---------- */
const fmtDefi = (d, v) => d.mesure === "nombre" ? `${v} fois` : eur(v);
const SYM_DEFI = { "Réussi": "✓", "Raté": "✕", "En cours": "…", "À confirmer": "?" };
function casesDefi(hist) {
  return h("div", { class: "histo" }, ...hist.map((x) => h("span", {
    class: "case " + ({ "Réussi": "ok", "Raté": "ko" }[x.statut] || "partiel"),
    title: `${moisLong(x.mois)} : ${x.statut} (${x.valeur})` }, SYM_DEFI[x.statut])));
}
async function rendreDefis() {
  const d = await api("/api/defis");
  $("#d-note").textContent = `Défis de ${moisLong(d.mois)} · opérations connues jusqu'au ${dateFr(d.donnees_au)}. `
    + "Le résultat se met à jour à chaque relevé ; un défi n'est « Réussi » qu'une fois le mois terminé et le détail carte connu.";
  $("#d-actifs").replaceChildren(...(d.actifs.length ? d.actifs.map((x) => {
    const c = x.courant;
    const stop = h("button", { class: "btn petit" }, "Arrêter");
    stop.addEventListener("click", async () => {
      if (!confirm(`Arrêter le défi « ${x.libelle} » ? Son historique est conservé.`)) return;
      try { await post("/api/defi", { arreter: x.id }); toast("Défi arrêté"); rendreDefis(); } catch (e) { erreur(e); }
    });
    const reste = c.reste >= 0 ? (x.mesure === "nombre" ? `encore ${c.reste} fois possible(s)` : `reste ${eur(c.reste)}`)
      : `dépassé de ${fmtDefi(x, -c.reste)}`;
    return h("article", { class: "carte jauge-carte defi" },
      h("div", { class: "jc-tete" }, h("h2", { title: x.libelle }, x.libelle), puce(c.niveau, c.statut)),
      h("div", { class: "jc-chiffres" }, h("span", { class: "val" }, fmtDefi(x, c.valeur)), h("span", { class: "muet" }, ` / ${fmtDefi(x, x.seuil)}`),
        h("span", { class: "jc-reste " + (c.reste < 0 ? "neg" : "") }, reste)),
      x.seuil > 0 ? jaugeBarre(c.valeur, x.seuil, 0, c.niveau, false, true) : h("div", { class: "jauge" }, h("span", { class: "rempli", style: `width:${c.valeur > 0 ? 100 : 0}%;background:${css(COULEUR_NIVEAU[c.niveau])}` })),
      h("div", { class: "jc-pied" }, casesDefi(x.historique),
        h("span", { class: "muet" }, x.serie >= 1 ? `série : ${x.serie} mois` : `réussi ${x.reussis}/${x.termines}`)),
      h("div", { class: "defi-pied" }, h("span", { class: "muet petit" }, `depuis ${moisLong(x.debut)}`), stop));
  }) : [h("article", { class: "carte vide" }, h("h2", {}, "Aucun défi en cours"), h("p", { class: "sous" }, "Choisis-en un parmi les suggestions ci-dessous ou crée le tien."))]));

  const plein = d.actifs.length >= d.max;
  $("#d-suggestions").replaceChildren(...(d.suggestions.length ? d.suggestions.map((p) => {
    const b = h("button", { class: "btn petit primaire", disabled: plein }, "Relever");
    b.addEventListener("click", async () => {
      try { await post("/api/defi", p); toast("Défi lancé : " + p.libelle); rendreDefis(); } catch (e) { erreur(e); }
    });
    const md = p.mois_dernier;
    return h("div", { class: "suggestion" },
      h("div", {}, h("b", {}, p.libelle), h("div", { class: "muet petit" }, p.pourquoi),
        h("div", { class: "petit" }, `Le mois dernier : `, puce(md.niveau, md.statut === "À confirmer" ? "aurait tenu" : md.statut === "Raté" ? "raté" : "réussi"))),
      b);
  }) : [h("p", { class: "sous" }, "Rien à suggérer : tous tes postes sont dans le budget.")]));

  // formulaire
  const f = $("#d-form");
  const cats = etat.meta.categories.filter((c) => c.type === "Dépense" && !["À classer", "Virement interne", "Carte – non détaillé", "Exclu (doublon)", etat.meta.params.categorie_scolarite].includes(c.nom));
  f.elements["cible-cat"].replaceChildren(...cats.map((c) => h("option", { value: c.nom }, c.nom)));
  try {
    const hb = await api("/api/habitudes");
    $("#d-marchands").replaceChildren(...hb.liste.map((x) => h("option", { value: x.marchand })));
  } catch { /* liste facultative */ }
  majFormDefi();

  const anc = $("#d-anciens");
  anc.hidden = !d.anciens.length;
  anc.replaceChildren(h("h2", {}, "Défis terminés"), h("table", { class: "table" }, h("tbody", {}, ...d.anciens.map((x) => h("tr", {},
    h("td", {}, x.libelle), h("td", {}, `${moisLong(x.debut)} → ${moisLong(x.fin)}`), h("td", { class: "m" }, `réussi ${x.reussis}/${x.termines}`))))));
}
function majFormDefi() {
  const f = $("#d-form"), p = f.elements.portee.value;
  f.elements["cible-cat"].hidden = p !== "categorie";
  f.elements["cible-marchand"].hidden = p !== "marchand";
  f.elements.mesure.disabled = p === "train_de_vie";
  if (p === "train_de_vie") f.elements.mesure.value = "montant";
}
$("#d-form").elements.portee.addEventListener("change", majFormDefi);
$("#d-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const f = e.target, p = f.elements.portee.value;
  const corps = { portee: p, mesure: f.elements.mesure.value, seuil: f.elements.seuil.value,
    cible: p === "categorie" ? f.elements["cible-cat"].value : p === "marchand" ? f.elements["cible-marchand"].value.trim().toLowerCase() : null };
  try { await post("/api/defi", corps); toast("Défi lancé"); f.elements.seuil.value = ""; rendreDefis(); } catch (err) { erreur(err); }
});

/* ---------- navigation ---------- */
function afficherVue(v) {
  etat.vue = v;
  document.querySelectorAll(".onglets button").forEach((b) => b.setAttribute("aria-selected", String(b.dataset.vue === v)));
  document.querySelectorAll(".vue").forEach((s) => (s.hidden = s.id !== "vue-" + v));
  cacherBulle();
  const f = { tableau: () => chargerTableau(), jauges: rendreJauges, habitudes: rendreHabitudes, rapports: rendreRapports, defis: rendreDefis, simulateur: chargerSimulateur, prets: rendrePrets, operations: rendreOperations, aclasser: rendreAClasser, reglages: rendreBudgets, import: rendreImport }[v];
  Promise.resolve(f()).catch(erreur);
  try { localStorage.setItem("fin-vue", v); } catch { /* stockage indisponible */ }
}
async function rafraichirMeta() {
  etat.meta = await api("/api/meta");
  const b = $("#badge-aclasser");
  b.textContent = etat.meta.a_classer; b.hidden = !etat.meta.a_classer;
  const fc = $("#f-categorie"), val = fc.value;
  fc.replaceChildren(h("option", { value: "" }, "Toutes catégories"), ...etat.meta.categories.map((c) => h("option", { value: c.nom }, c.nom)));
  fc.value = val;
}
async function chargerTableau(force = false) {
  if (force || !etat.dash || etat.dash.mois !== etat.mois) etat.dash = await api("/api/dashboard" + (etat.mois ? "?mois=" + etat.mois : ""));
  const d = etat.dash;
  etat.mois = d.mois;
  const sel = $("#mois");
  sel.replaceChildren(...[...d.mois_disponibles].reverse().map((m) => h("option", { value: m, selected: m === d.mois }, moisLong(m))));
  if (etat.vue === "tableau") rendreTableau(d);
}
function choisirMois(m) {
  etat.mois = m;
  chargerTableau().then(() => { if (etat.vue === "operations") rendreOperations(); if (etat.vue === "jauges") rendreJauges(); }).catch(erreur);
}

document.querySelectorAll(".onglets button").forEach((b) => b.addEventListener("click", () => afficherVue(b.dataset.vue)));
$("#mois").addEventListener("change", (e) => choisirMois(e.target.value));
$("#mois-prec").addEventListener("click", () => { const l = etat.dash.mois_disponibles, i = l.indexOf(etat.mois); if (i > 0) choisirMois(l[i - 1]); });
$("#mois-suiv").addEventListener("click", () => { const l = etat.dash.mois_disponibles, i = l.indexOf(etat.mois); if (i < l.length - 1) choisirMois(l[i + 1]); });
let tempo;
$("#f-texte").addEventListener("input", () => { clearTimeout(tempo); tempo = setTimeout(() => rendreOperations().catch(erreur), 250); });
["#f-categorie", "#f-compte", "#f-tous-mois", "#f-internes"].forEach((id) => $(id).addEventListener("change", () => rendreOperations().catch(erreur)));
$("#valider-tout").addEventListener("click", async () => {
  try {
    const { operations } = await api("/api/operations?statut=a_classer&internes=1");
    const ids = operations.filter((o) => o.suggestion).map((o) => o.id);
    const r = await post("/api/valider", { ids });
    toast(`${r.validees} suggestion(s) validée(s)`);
    await rafraichirMeta(); rendreAClasser();
  } catch (e) { erreur(e); }
});
$("#form-cat").addEventListener("submit", async (e) => {
  e.preventDefault();
  const f = new FormData(e.target);
  try { await post("/api/categorie", Object.fromEntries(f)); e.target.reset(); await rafraichirMeta(); rendreBudgets(); toast("Catégorie ajoutée"); } catch (err) { erreur(err); }
});
$("#form-solde").addEventListener("submit", async (e) => {
  e.preventDefault();
  try { await post("/api/solde", Object.fromEntries(new FormData(e.target))); e.target.reset(); await rafraichirMeta(); rendreImport(); etat.dash = null; toast("Solde enregistré"); } catch (err) { erreur(err); }
});
const depot = $("#depot");
$("#fichier").addEventListener("change", (e) => preparerImport(e.target.files[0]));
["dragenter", "dragover"].forEach((t) => depot.addEventListener(t, (e) => { e.preventDefault(); depot.classList.add("survol"); }));
["dragleave", "drop"].forEach((t) => depot.addEventListener(t, (e) => { e.preventDefault(); depot.classList.remove("survol"); }));
depot.addEventListener("drop", (e) => preparerImport(e.dataTransfer.files[0]));
matchMedia("(prefers-color-scheme: dark)").addEventListener("change", () => { majBascule(); etat.vue === "tableau" && etat.dash && rendreTableau(etat.dash); });

/* ---------- thème clair / sombre ---------- */
const themeSombre = () => (document.documentElement.dataset.theme || (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light")) === "dark";
function majBascule() {
  const sombre = themeSombre(), b = $("#bascule-theme");
  b.classList.toggle("sombre", sombre);
  b.querySelector("span").textContent = sombre ? "Passer au thème clair" : "Passer au thème sombre";
}
$("#bascule-theme").addEventListener("click", () => {
  const t = themeSombre() ? "light" : "dark";
  document.documentElement.dataset.theme = t;
  try { localStorage.setItem("fin-theme", t); } catch { /* stockage indisponible */ }
  majBascule();
  if (etat.vue) afficherVue(etat.vue);   // redessine les graphiques avec les nouvelles couleurs
});
majBascule();

(async () => {
  try {
    const qs = new URLSearchParams(location.search);
    if (/^\d{4}-\d{2}$/.test(qs.get("mois") || "")) etat.mois = qs.get("mois");
    await rafraichirMeta();
    await chargerTableau();
    let v = "tableau";
    try { v = localStorage.getItem("fin-vue") || (etat.meta.imports.length ? "tableau" : "import"); } catch { /* rien */ }
    const VUES = ["tableau", "jauges", "habitudes", "defis", "rapports", "simulateur", "prets", "operations", "aclasser", "reglages", "import"];
    if (VUES.includes(qs.get("vue"))) v = qs.get("vue");
    if (!VUES.includes(v)) v = v === "budgets" ? "reglages" : "tableau";
    afficherVue(v);
  } catch (e) { erreur(e); }
})();
