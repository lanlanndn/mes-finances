"""Suivi des budgets (jauges), habitudes récurrentes à couper et rapports mensuels."""
from __future__ import annotations

import calendar
import collections
import datetime as dt
import json
import shutil
import statistics
import subprocess
from pathlib import Path

import fin
import prets
from fin import CAT_CARTE_NON_DETAILLE, CAT_INTERNE, fin_de_mois, mois_suivant

SCHEMA = """
CREATE TABLE IF NOT EXISTS coupes(
  marchand TEXT PRIMARY KEY, depuis TEXT NOT NULL, mensuel_avant REAL NOT NULL, categorie TEXT, note TEXT);
CREATE TABLE IF NOT EXISTS rapports(
  mois TEXT PRIMARY KEY, genere TEXT NOT NULL, definitif INTEGER NOT NULL, donnees TEXT NOT NULL);
"""
MOIS_LONGS = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre",
              "octobre", "novembre", "décembre"]
EXCLUES_HABITUDES = (CAT_CARTE_NON_DETAILLE, CAT_INTERNE, "Exclu (doublon)")


def preparer(con):
    con.executescript(SCHEMA)


def _derniere(con) -> dt.date:
    d = con.execute("SELECT MAX(date) FROM operations WHERE statut!='provisoire'").fetchone()[0]
    return dt.date.fromisoformat(d) if d else dt.date.today()


def dernier_mois_complet(con) -> str:
    j = _derniere(con)
    return f"{j:%Y-%m}" if j == fin_de_mois(f"{j:%Y-%m}") else mois_suivant(f"{j:%Y-%m}", -1)


def _depenses_par_mois(con, debut: str, fin_: str) -> dict:
    agg = collections.defaultdict(float)
    for r in con.execute("SELECT substr(date,1,7) m, categorie, SUM(montant) s FROM operations WHERE type='Dépense' "
                         "AND substr(date,1,7) BETWEEN ? AND ? GROUP BY 1,2", (debut, fin_)):
        agg[(r["m"], r["categorie"])] += r["s"]
    for m, v in prets.interets_par_mois(con, _derniere(con)).items():   # part intérêts des mensualités de prêt
        if debut <= m <= fin_:
            agg[(m, prets.CAT_INTERETS)] += v
    return agg


def _statut(depense: float, budget: float, avancement: float) -> tuple[str, str]:
    """(niveau, libellé) d'une jauge. avancement = part du mois écoulée (1 si mois terminé)."""
    if depense > budget + 0.5:
        return "critical", "Dépassé"
    if avancement < 1:
        if depense > budget * avancement * 1.1 + 5:
            return "warning", "Au-dessus du rythme"
        return "good", "Dans le rythme"
    if depense > budget * 0.9:
        return "warning", "Limite"
    return "good", "Tenu"


# --------------------------------------------------------------------------- jauges

def suivi_budgets(con, mois: str | None = None) -> dict:
    preparer(con)
    P = fin.params(con)
    scol = P["categorie_scolarite"]
    derniere = _derniere(con)
    mois = mois or dernier_mois_complet(con)
    jours = calendar.monthrange(*map(int, mois.split("-")))[1]
    if mois < f"{derniere:%Y-%m}" or derniere.day == jours:
        avancement = 1.0
    elif mois == f"{derniere:%Y-%m}":
        avancement = derniere.day / jours
    else:
        avancement = 0.0
    hist = [mois_suivant(mois, -i) for i in range(5, -1, -1)]
    hist = [m for m in hist if m >= P["debut_suivi"]] or [mois]   # base vide : au moins le mois affiché
    agg = _depenses_par_mois(con, hist[0], mois)
    prov = con.execute("SELECT COALESCE(SUM(montant),0) FROM operations WHERE statut='provisoire' "
                       "AND substr(date,1,7)=?", (mois,)).fetchone()[0]

    def historique(nom, budget):
        out = []
        for m in hist:
            v = agg.get((m, nom), 0.0)
            partiel = m == mois and avancement < 1
            out.append({"mois": m, "depense": round(v, 2), "ok": v <= budget + 0.5, "partiel": partiel})
        return out

    def serie_ok(h):
        n = 0
        for x in reversed([x for x in h if not x["partiel"]]):
            if not x["ok"]:
                break
            n += 1
        return n

    lignes, sans_budget = [], []
    for c in con.execute("SELECT * FROM categories WHERE type='Dépense' ORDER BY ordre, nom"):
        if c["nom"] in (scol, CAT_INTERNE, "Exclu (doublon)"):
            continue
        dep = agg.get((mois, c["nom"]), 0.0)
        if not c["budget"]:
            if dep > 0.004:
                sans_budget.append({"categorie": c["nom"], "depense": round(dep, 2)})
            continue
        b = float(c["budget"])
        niveau, libelle = _statut(dep, b, avancement)
        h = historique(c["nom"], b)
        lignes.append({"categorie": c["nom"], "depense": round(dep, 2), "budget": b, "ratio": dep / b,
                       "reste": round(b - dep, 2), "attendu": round(b * avancement, 2), "niveau": niveau,
                       "libelle": libelle, "historique": h, "serie": serie_ok(h),
                       "mois_tenus": sum(1 for x in h if x["ok"] and not x["partiel"]),
                       "mois_comptes": sum(1 for x in h if not x["partiel"])})
    lignes.sort(key=lambda x: -x["depense"])

    budget_total = sum(x["budget"] for x in lignes)
    total = sum(x["depense"] for x in lignes) + sum(x["depense"] for x in sans_budget)
    niveau, libelle = _statut(total, budget_total, avancement)
    h_tot = []
    for m in hist:
        v = sum(val for (mm, cat), val in agg.items() if mm == m and cat not in (scol, CAT_INTERNE, "Exclu (doublon)"))
        h_tot.append({"mois": m, "depense": round(v, 2), "ok": v <= budget_total + 0.5,
                      "partiel": m == mois and avancement < 1})
    return {
        "mois": mois, "avancement": round(avancement, 3), "jour": derniere.isoformat(),
        "provisoire": round(prov, 2),
        "total": {"depense": round(total, 2), "budget": round(budget_total, 2), "reste": round(budget_total - total, 2),
                  "attendu": round(budget_total * avancement, 2), "niveau": niveau, "libelle": libelle,
                  "historique": h_tot, "serie": serie_ok(h_tot)},
        "tenus": sum(1 for x in lignes if x["niveau"] != "critical"), "nb": len(lignes),
        "lignes": lignes, "sans_budget": sorted(sans_budget, key=lambda x: -x["depense"]),
    }


# --------------------------------------------------------------------------- habitudes

def habitudes(con, mois: str | None = None) -> dict:
    """Commerçants récurrents sur les 6 derniers mois complets : abonnements et habitudes."""
    preparer(con)
    P = fin.params(con)
    fin_m = mois or dernier_mois_complet(con)
    mois_l = [mois_suivant(fin_m, -i) for i in range(5, -1, -1)]
    mois_l = [m for m in mois_l if m >= P["debut_suivi"]] or [fin_m]
    n = len(mois_l)
    par = collections.defaultdict(lambda: {"total": 0.0, "nb": 0, "mois": collections.defaultdict(float),
                                           "cats": collections.Counter(), "montants": [], "dernier": ""})
    for r in con.execute("SELECT date, libelle, montant, categorie FROM operations WHERE type='Dépense' "
                         "AND statut='ok' AND substr(date,1,7) BETWEEN ? AND ? AND categorie NOT IN (?,?,?,?)",
                         (mois_l[0], fin_m, *EXCLUES_HABITUDES, P["categorie_scolarite"])):
        k = fin.cle_marchand(r["libelle"])
        if not k:
            continue
        x = par[k]
        x["total"] += r["montant"]
        x["nb"] += 1
        x["mois"][r["date"][:7]] += r["montant"]
        x["cats"][r["categorie"]] += 1
        x["montants"].append(r["montant"])
        x["dernier"] = max(x["dernier"], r["date"])
    coupes = {r["marchand"]: dict(r) for r in con.execute("SELECT * FROM coupes")}
    liste = []
    for k, x in par.items():
        nb_mois = sum(1 for v in x["mois"].values() if v > 0)
        if x["total"] <= 0 or (nb_mois < 3 and x["nb"] < 6):
            continue
        med = statistics.median(x["montants"])
        abonnement = (x["nb"] <= nb_mois + 1 and nb_mois >= 3
                      and all(abs(v - med) <= max(2, med * 0.25) for v in x["montants"]))
        mensuel = x["total"] / n
        liste.append({
            "marchand": k, "categorie": x["cats"].most_common(1)[0][0],
            "type": "Abonnement" if abonnement else "Habitude",
            "passages": x["nb"], "passages_mois": round(x["nb"] / n, 1), "mois_actifs": nb_mois,
            "panier": round(x["total"] / x["nb"], 2), "mensuel": round(mensuel, 2), "annuel": round(mensuel * 12),
            "par_mois": [round(x["mois"].get(m, 0.0), 2) for m in mois_l], "dernier": x["dernier"],
            "coupe": k in coupes,
        })
    liste.sort(key=lambda y: -y["mensuel"])
    return {"periode": mois_l, "liste": liste, "total_mensuel": round(sum(y["mensuel"] for y in liste), 2),
            "coupes": suivi_coupes(con), "mois_reference": fin_m}


def suivi_coupes(con) -> dict:
    preparer(con)
    derniere = _derniere(con)
    m_complet = dernier_mois_complet(con)
    mois_courant = f"{derniere:%Y-%m}"
    out, total = [], 0.0
    for c in con.execute("SELECT * FROM coupes ORDER BY depuis, marchand"):
        reel = collections.defaultdict(float)
        for r in con.execute("SELECT date, libelle, montant FROM operations WHERE type='Dépense' AND statut!='provisoire' "
                             "AND date>=?", (c["depuis"] + "-01",)):
            if fin.cle_marchand(r["libelle"]) == c["marchand"]:
                reel[r["date"][:7]] += r["montant"]
        mois_suivis = []
        m = c["depuis"]
        while m <= m_complet:
            mois_suivis.append({"mois": m, "depense": round(reel.get(m, 0.0), 2),
                                "economie": round(c["mensuel_avant"] - reel.get(m, 0.0), 2)})
            m = mois_suivant(m)
        eco = sum(x["economie"] for x in mois_suivis)
        total += eco
        en_cours = round(reel.get(mois_courant, 0.0), 2) if mois_courant > m_complet and mois_courant >= c["depuis"] else None
        dern = mois_suivis[-1]["depense"] if mois_suivis else None
        if dern is None:
            etat = "En attente du premier mois"
        elif dern < 0.5:
            etat = "Coupé"
        elif dern <= c["mensuel_avant"] * 0.6:
            etat = "Réduit"
        else:
            etat = "Pas encore réduit"
        out.append({**dict(c), "mois": mois_suivis, "economie": round(eco, 2), "en_cours": en_cours, "etat": etat})
    return {"liste": out, "economie_totale": round(total, 2)}


def couper(con, marchand: str, retirer: bool = False) -> dict:
    preparer(con)
    if retirer:
        con.execute("DELETE FROM coupes WHERE marchand=?", (marchand,))
        con.commit()
        return {"ok": True}
    h = next((x for x in habitudes(con)["liste"] if x["marchand"] == marchand), None)
    if not h:
        raise ValueError("commerçant inconnu ou pas récurrent")
    depuis = max(mois_suivant(dernier_mois_complet(con)), f"{dt.date.today():%Y-%m}")   # pas de suivi rétroactif
    con.execute("INSERT OR REPLACE INTO coupes VALUES(?,?,?,?,NULL)", (marchand, depuis, h["mensuel"], h["categorie"]))
    con.commit()
    return {"ok": True, "depuis": depuis, "mensuel_avant": h["mensuel"]}


# --------------------------------------------------------------------------- rapports

def _nb_ops(con, mois, categorie):
    return con.execute("SELECT COUNT(*) FROM operations WHERE type='Dépense' AND categorie=? AND montant>0 "
                       "AND substr(date,1,7)=?", (categorie, mois)).fetchone()[0]


def generer_rapport(con, mois: str) -> dict:
    preparer(con)
    d = fin.tableau_de_bord(con, mois)
    P = d["params"]
    sb = suivi_budgets(con, mois)
    hb = habitudes(con, mois)
    r = d["resume"]
    serie = {s["mois"]: s for s in d["serie"]}
    prec = serie.get(mois_suivant(mois, -1))
    budget = sb["total"]["budget"]

    derapages = []
    for x in sb["lignes"]:
        if x["depense"] - x["budget"] < 5:
            continue
        nb = _nb_ops(con, mois, x["categorie"])
        panier = x["depense"] / nb if nb else 0
        derapages.append({"categorie": x["categorie"], "depense": x["depense"], "budget": x["budget"],
                          "ecart": round(x["depense"] - x["budget"], 2), "achats": nb, "panier": round(panier, 2),
                          "achats_cible": int(x["budget"] // panier) if panier else None})
    derapages.sort(key=lambda y: -y["ecart"])

    # échéancier de scolarité restant après ce mois
    mens = float(P.get("scolarite_mensualite") or 0)
    der = P.get("scolarite_derniere") or mois
    restantes, m = 0, mois_suivant(mois)
    while m <= der and mois >= mois_suivant(der, -12):
        restantes += 1
        m = mois_suivant(m)

    # conseils (3 au plus) et point fort
    conseils = []
    for x in derapages[:2]:
        txt = f"{x['categorie']} : {x['depense']:.0f} € pour {x['budget']:.0f} € prévus"
        if x["achats"] > 1 and x["achats_cible"]:
            txt += (f" ({x['achats']} opérations, {x['panier']:.0f} € en moyenne). En te limitant à "
                    f"{x['achats_cible']} le mois prochain, tu reviens dans le budget.")
        elif x["achats"] > 1:
            txt += f" ({x['achats']} opérations, {x['panier']:.0f} € en moyenne : une seule suffit à dépasser le budget)."
        else:
            txt += "."
        conseils.append(txt)
    candidate = next((y for y in hb["liste"] if not y["coupe"] and y["mensuel"] >= 10
                      and y["categorie"] != "Courses alimentaires"), None)
    if candidate and len(conseils) < 3:
        conseils.append(f"« {candidate['marchand']} » te coûte {candidate['mensuel']:.0f} €/mois, soit "
                        f"{candidate['annuel']} €/an ({candidate['passages_mois']} passage(s)/mois) : à couper ou réduire ? "
                        f"(onglet Habitudes)")
    epu = d.get("epuisement")
    if len(conseils) < 3:
        if restantes and mens:
            conseils.append(f"Scolarité : encore {restantes} mensualité(s) de {mens:.0f} € ({restantes * mens:.0f} €) "
                            f"à couvrir avec {d['bilan']['disponible']:.0f} € disponibles.")
        elif epu:
            conseils.append(f"Au rythme actuel, ton disponible tombe à zéro vers {dt.date.fromisoformat(epu['date']):%m/%Y}.")
    points_forts = []
    if prec and r["hors_scolarite"] < prec["hors_scolarite"] - 10:
        points_forts.append(f"Train de vie en baisse de {prec['hors_scolarite'] - r['hors_scolarite']:.0f} € "
                            f"par rapport à {MOIS_LONGS[int(mois_suivant(mois, -1)[5:]) - 1]}.")
    if r["hors_scolarite"] <= budget:
        points_forts.append("Train de vie dans le budget.")
    tenus = [x["categorie"] for x in sb["lignes"] if x["niveau"] == "good" and x["serie"] >= 2]
    if tenus:
        points_forts.append(f"Budget tenu au moins 2 mois de suite : {', '.join(tenus[:4])}.")
    if hb["coupes"]["economie_totale"] > 0:
        points_forts.append(f"{hb['coupes']['economie_totale']:.0f} € économisés grâce aux habitudes coupées.")

    _prep_defis(con)
    defis_mois = []
    for r in con.execute("SELECT * FROM defis WHERE debut<=? AND (fin IS NULL OR fin>=?)", (mois, mois)):
        e = evaluer_defi(con, dict(r), mois)
        defis_mois.append({"libelle": r["libelle"], "seuil": r["seuil"], "mesure": r["mesure"], **e})
    gagnes = [x for x in defis_mois if x["statut"] == "Réussi"]
    if gagnes:
        points_forts.insert(0, f"Défis réussis : {len(gagnes)}/{len(defis_mois)} ({', '.join(x['libelle'] for x in gagnes)}).")

    plan = []
    for m in d["mois_disponibles"]:
        if m > mois or m not in serie:
            continue
        plan.append({k: serie[m][k] for k in ("mois", "revenus", "hors_scolarite", "scolarite", "solde", "pret")})
    plan = plan[-12:]

    definitif = bool(d["mois_complet"] and not d["provisoire_dans_mois"])
    donnees = {
        "mois": mois, "genere": dt.datetime.now().isoformat(timespec="seconds"), "definitif": definitif,
        "provisoire": sb["provisoire"],
        "resume": r, "precedent": prec, "budget": budget, "reference": float(P["reference_hors_scolarite"]),
        "niveau": "good" if r["hors_scolarite"] <= budget else ("warning" if r["hors_scolarite"] <= budget * 1.15 else "critical"),
        "bilan": {k: d["bilan"][k] for k in ("disponible", "patrimoine_net", "epargne")},
        "courant": d["bilan"]["comptes"]["Compte courant"], "jour_bilan": d["jour_bilan"],
        "economies": d["economies"][-1]["cumul"] if d["economies"] else None,
        "epuisement": epu, "variation_patrimoine": d["rythme"]["variation_patrimoine"],
        "scolarite": {"restantes": restantes, "mensualite": mens, "total": round(restantes * mens, 2)},
        "categories": [{k: x[k] for k in ("categorie", "depense", "budget", "niveau", "libelle")} for x in sb["lignes"]],
        "sans_budget": sb["sans_budget"], "tenus": sb["tenus"], "nb_budgets": sb["nb"],
        "derapages": derapages[:3], "top_depenses": [{k: t[k] for k in ("date", "libelle", "categorie", "montant")}
                                                     for t in d["top_depenses"][:5]],
        "habitudes": [{k: y[k] for k in ("marchand", "mensuel", "annuel", "passages_mois", "coupe")}
                      for y in hb["liste"][:5]],
        "coupes": hb["coupes"]["economie_totale"],
        "defis": defis_mois,
        "conseils": conseils[:3], "points_forts": points_forts[:3], "plan": plan,
    }
    con.execute("INSERT OR REPLACE INTO rapports VALUES(?,?,?,?)",
                (mois, donnees["genere"], int(definitif), json.dumps(donnees, ensure_ascii=False)))
    con.commit()
    return donnees


def liste_rapports(con) -> list[dict]:
    preparer(con)
    out = []
    for r in con.execute("SELECT * FROM rapports ORDER BY mois DESC"):
        d = json.loads(r["donnees"])
        out.append({"mois": r["mois"], "genere": r["genere"], "definitif": bool(r["definitif"]),
                    "train_de_vie": d["resume"]["hors_scolarite"], "budget": d["budget"],
                    "solde": d["resume"]["solde"], "niveau": d["niveau"]})
    return out


def rapport(con, mois: str) -> dict | None:
    preparer(con)
    r = con.execute("SELECT donnees FROM rapports WHERE mois=?", (mois,)).fetchone()
    return json.loads(r["donnees"]) if r else None


def notifier(d: dict):
    if not shutil.which("notify-send"):
        return
    r = d["resume"]
    corps = (f"Train de vie {r['hors_scolarite']:.0f} € / budget {d['budget']:.0f} €\n"
             f"Solde du mois {r['solde']:+.0f} € · disponible {d['bilan']['disponible']:.0f} €")
    if d["conseils"]:
        corps += "\n→ " + d["conseils"][0]
    try:
        subprocess.run(["notify-send", "-a", "Mes finances", "-i", "mes-finances",
                        f"Rapport de {MOIS_LONGS[int(d['mois'][5:]) - 1]} {d['mois'][:4]}", corps],
                       timeout=5, check=False)
    except (OSError, subprocess.SubprocessError):
        pass


def rafraichir_rapports(con, apres_import: bool = False) -> list[str]:
    """Régénère les rapports des 2 derniers mois complets (tous les mois si aucun rapport n'existe).
    Après un import, la notification attend que plus rien ne soit « à classer »."""
    preparer(con)
    P = fin.params(con)
    dernier = dernier_mois_complet(con)
    if con.execute("SELECT COUNT(*) FROM rapports").fetchone()[0] == 0:
        a_faire, m = [], P["debut_suivi"]
        while m <= dernier:
            a_faire.append(m)
            m = mois_suivant(m)
    else:
        a_faire = [mois_suivant(dernier, -1), dernier]
    # le mois en cours (incomplet) n'a pas de rapport ; un rapport plus récent que le dernier mois complet est supprimé
    con.execute("DELETE FROM rapports WHERE mois>?", (dernier,))
    faits = {m: generer_rapport(con, m) for m in a_faire if m >= P["debut_suivi"]}
    try:
        exporter_correspondances(con)
    except OSError:
        pass
    if apres_import:
        con.execute("INSERT OR REPLACE INTO params VALUES('rapport_a_notifier', ?)", (dernier,))
        con.commit()
    attente = con.execute("SELECT valeur FROM params WHERE cle='rapport_a_notifier'").fetchone()
    a_classer = con.execute("SELECT COUNT(*) FROM operations WHERE statut='a_classer'").fetchone()[0]
    if attente and attente[0] and a_classer == 0:
        d = faits.get(attente[0]) or rapport(con, attente[0])
        if d:
            notifier(d)
        con.execute("DELETE FROM params WHERE cle='rapport_a_notifier'")
        con.commit()
    return list(faits)


# --------------------------------------------------------------------------- défis du mois

SCHEMA_DEFIS = """
CREATE TABLE IF NOT EXISTS defis(
  id INTEGER PRIMARY KEY, portee TEXT NOT NULL,      -- categorie | marchand | train_de_vie
  cible TEXT, mesure TEXT NOT NULL,                  -- montant | nombre
  seuil REAL NOT NULL, debut TEXT NOT NULL, fin TEXT, libelle TEXT);
"""
MAX_DEFIS = 5
PAR_NOMBRE = ("Restaurants & fast-food", "Bars, sorties & soirées", "Achats en ligne",
              "Distributeurs & petites conso", "Shopping, vêtements & équipement", "Tabac")


def _prep_defis(con):
    preparer(con)
    con.executescript(SCHEMA_DEFIS)


def libelle_defi(portee, cible, mesure, seuil) -> str:
    s = f"{seuil:.0f}"
    if portee == "train_de_vie":
        return f"Train de vie ≤ {s} €"
    nom = cible if portee == "categorie" else f"« {cible} »"
    if mesure == "nombre":
        return f"{nom} : {s} fois maximum" if seuil else f"{nom} : aucun achat"
    return f"{nom} : zéro dépense" if seuil == 0 else f"{nom} ≤ {s} €"


def valeur_defi(con, d: dict, mois: str) -> float:
    P = fin.params(con)
    if d["portee"] == "train_de_vie":
        return con.execute("SELECT COALESCE(SUM(montant),0) FROM operations WHERE type='Dépense' AND substr(date,1,7)=? "
                           "AND categorie NOT IN (?,?,?)", (mois, P["categorie_scolarite"], CAT_INTERNE,
                                                            "Exclu (doublon)")).fetchone()[0]
    if d["portee"] == "categorie":
        if d["mesure"] == "nombre":
            return con.execute("SELECT COUNT(*) FROM operations WHERE type='Dépense' AND montant>0 AND categorie=? "
                               "AND substr(date,1,7)=?", (d["cible"], mois)).fetchone()[0]
        return con.execute("SELECT COALESCE(SUM(montant),0) FROM operations WHERE type='Dépense' AND categorie=? "
                           "AND substr(date,1,7)=?", (d["cible"], mois)).fetchone()[0]
    total, nb = 0.0, 0
    cible = d["cible"]
    for r in con.execute("SELECT libelle, montant FROM operations WHERE type='Dépense' AND substr(date,1,7)=?", (mois,)):
        k = fin.cle_marchand(r["libelle"])
        if k == cible or (len(cible) >= 4 and cible in k):
            total += r["montant"]
            nb += r["montant"] > 0
    return nb if d["mesure"] == "nombre" else total


def _etat_mois(con, mois: str) -> tuple[bool, bool]:
    """(mois terminé, achats carte encore estimés dans le mois)."""
    derniere = _derniere(con)
    complet = mois < f"{derniere:%Y-%m}" or derniere == fin_de_mois(mois)
    prov = con.execute("SELECT COUNT(*) FROM operations WHERE statut='provisoire' AND substr(date,1,7)=?",
                       (mois,)).fetchone()[0] > 0
    return complet, prov


def evaluer_defi(con, d: dict, mois: str) -> dict:
    v = round(valeur_defi(con, d, mois), 2)
    complet, prov = _etat_mois(con, mois)
    if not complet and mois > f"{_derniere(con):%Y-%m}":
        complet = False
    depasse = v > d["seuil"] + 0.004
    if depasse:
        statut, niveau = "Raté", "critical"
    elif not complet:
        statut, niveau = "En cours", "warning"
    elif prov and d["portee"] != "train_de_vie":
        statut, niveau = "À confirmer", "warning"   # achats carte de fin de mois pas encore détaillés
    else:
        statut, niveau = "Réussi", "good"
    return {"mois": mois, "valeur": v, "statut": statut, "niveau": niveau, "complet": complet,
            "reste": round(d["seuil"] - v, 2)}


def defis(con, mois: str | None = None) -> dict:
    _prep_defis(con)
    mois = mois or f"{dt.date.today():%Y-%m}"
    derniere = _derniere(con)
    out = []
    for r in con.execute("SELECT * FROM defis ORDER BY debut, id"):
        d = dict(r)
        if d["fin"] and d["fin"] < d["debut"]:
            continue
        actif = d["debut"] <= mois and (not d["fin"] or d["fin"] >= mois)
        historique, m = [], d["debut"]
        fin_hist = min(d["fin"] or mois, mois)
        while m <= fin_hist:
            historique.append(evaluer_defi(con, d, m))
            m = mois_suivant(m)
        serie = 0
        for x in reversed([x for x in historique if x["statut"] in ("Réussi", "Raté")]):
            if x["statut"] != "Réussi":
                break
            serie += 1
        d.update({"actif": actif, "libelle": d["libelle"] or libelle_defi(d["portee"], d["cible"], d["mesure"], d["seuil"]),
                  "courant": evaluer_defi(con, d, mois) if actif else None, "historique": historique[-6:],
                  "serie": serie, "reussis": sum(1 for x in historique if x["statut"] == "Réussi"),
                  "termines": sum(1 for x in historique if x["statut"] in ("Réussi", "Raté"))})
        out.append(d)
    actifs = [d for d in out if d["actif"]]
    return {"mois": mois, "donnees_au": derniere.isoformat(), "actifs": actifs,
            "anciens": [d for d in out if not d["actif"] and d["fin"]],
            "suggestions": suggestions_defis(con, actifs), "max": MAX_DEFIS}


def suggestions_defis(con, actifs: list[dict]) -> list[dict]:
    ref = dernier_mois_complet(con)
    sb = suivi_budgets(con, ref)
    deja = {(d["portee"], d["cible"]) for d in actifs}
    props = []
    for x in sorted((y for y in sb["lignes"] if y["depense"] > y["budget"] + 5), key=lambda y: y["budget"] - y["depense"]):
        if ("categorie", x["categorie"]) in deja:
            continue
        nb = _nb_ops(con, ref, x["categorie"])
        if nb >= 4 and x["categorie"] in PAR_NOMBRE:
            panier = x["depense"] / nb
            props.append({"portee": "categorie", "cible": x["categorie"], "mesure": "nombre",
                          "seuil": max(1, int(x["budget"] // panier)),
                          "pourquoi": f"{nb} fois en {MOIS_LONGS[int(ref[5:]) - 1]} ({panier:.0f} € en moyenne) pour {x['budget']:.0f} € de budget"})
        else:
            props.append({"portee": "categorie", "cible": x["categorie"], "mesure": "montant", "seuil": x["budget"],
                          "pourquoi": f"{x['depense']:.0f} € en {MOIS_LONGS[int(ref[5:]) - 1]} pour {x['budget']:.0f} € de budget"})
    for y in habitudes(con, ref)["liste"]:
        if y["categorie"] in ("Courses alimentaires", "Frais bancaires & agios") or ("marchand", y["marchand"]) in deja:
            continue
        if y["mensuel"] >= 10:
            if y["type"] == "Abonnement":
                mesure, seuil = "montant", 0
            elif y["passages_mois"] >= 2:
                mesure, seuil = "nombre", max(1, int(y["passages_mois"] // 2))
            else:
                mesure, seuil = "montant", max(5, round(y["mensuel"] / 2 / 5) * 5)
            props.append({"portee": "marchand", "cible": y["marchand"], "mesure": mesure,
                          "seuil": seuil, "pourquoi": f"{y['mensuel']:.0f} €/mois en moyenne, {y['passages_mois']} passage(s)/mois"})
            break
    if ("train_de_vie", None) not in deja:
        props.append({"portee": "train_de_vie", "cible": None, "mesure": "montant", "seuil": sb["total"]["budget"],
                      "pourquoi": f"{sb['total']['depense']:.0f} € en {MOIS_LONGS[int(ref[5:]) - 1]}"})
    # ordre : 2 postes qui dérapent, l'habitude, le train de vie, puis les autres postes
    cats = [p for p in props if p["portee"] == "categorie"]
    autres = [p for p in props if p["portee"] != "categorie"]
    props = cats[:2] + autres + cats[2:]
    for p in props:
        p["libelle"] = libelle_defi(p["portee"], p["cible"], p["mesure"], p["seuil"])
        p["mois_dernier"] = evaluer_defi(con, p, ref)
    return props[:5]


def ajouter_defi(con, portee, cible, mesure, seuil) -> dict:
    _prep_defis(con)
    if portee not in ("categorie", "marchand", "train_de_vie") or mesure not in ("montant", "nombre"):
        raise ValueError("défi invalide")
    if portee == "train_de_vie":
        cible, mesure = None, "montant"
    elif not cible:
        raise ValueError("cible manquante")
    seuil = float(seuil)
    if seuil < 0:
        raise ValueError("seuil négatif")
    mois = f"{dt.date.today():%Y-%m}"
    n = con.execute("SELECT COUNT(*) FROM defis WHERE debut<=? AND (fin IS NULL OR fin>=?)", (mois, mois)).fetchone()[0]
    if n >= MAX_DEFIS:
        raise ValueError(f"{MAX_DEFIS} défis actifs au maximum")
    cur = con.execute("INSERT INTO defis(portee,cible,mesure,seuil,debut,fin,libelle) VALUES(?,?,?,?,?,NULL,?)",
                      (portee, cible, mesure, seuil, mois, libelle_defi(portee, cible, mesure, seuil)))
    con.commit()
    return {"ok": True, "id": cur.lastrowid}


def arreter_defi(con, id_: int) -> dict:
    """Arrête un défi à la fin du mois précédent (garde l'historique) ; s'il a commencé ce mois-ci, le supprime."""
    _prep_defis(con)
    mois = f"{dt.date.today():%Y-%m}"
    d = con.execute("SELECT * FROM defis WHERE id=?", (id_,)).fetchone()
    if not d:
        raise ValueError("défi inconnu")
    if d["debut"] >= mois:
        con.execute("DELETE FROM defis WHERE id=?", (id_,))
    else:
        con.execute("UPDATE defis SET fin=? WHERE id=?", (mois_suivant(mois, -1), id_))
    con.commit()
    return {"ok": True}


# --------------------------------------------------------------------------- correspondances commerçant → catégorie

FICHIER_CORRESP = fin.DATA_DIR / "correspondances.md"
DEBUT_MANUEL, FIN_MANUEL = "<!-- INDICATIONS : début (conservé à chaque régénération) -->", "<!-- INDICATIONS : fin -->"


def exporter_correspondances(con, chemin: Path = FICHIER_CORRESP) -> Path:
    """Écrit la mémoire de classement (règles + commerçants déjà classés) en Markdown lisible.
    La section « Indications » écrite à la main est conservée."""
    manuel = ("- (exemple) LE FOURNIL DU PARC → Restaurants & fast-food : boulangerie\n")
    if chemin.exists():
        t = chemin.read_text(encoding="utf-8")
        if DEBUT_MANUEL in t and FIN_MANUEL in t:
            manuel = t.split(DEBUT_MANUEL, 1)[1].split(FIN_MANUEL, 1)[0].strip("\n") + "\n"
    par = collections.defaultdict(collections.Counter)
    exemple = {}
    for r in con.execute("SELECT libelle, categorie, type FROM operations WHERE statut='ok' AND type IN ('Dépense','Revenu') "
                         "AND categorie NOT IN (?, 'Exclu (doublon)')", (CAT_CARTE_NON_DETAILLE,)):
        k = fin.cle_marchand(r["libelle"])
        if k:
            par[k][r["categorie"]] += 1
            exemple.setdefault(k, r["libelle"][:70])
    groupes = collections.defaultdict(list)
    for k, cnt in par.items():
        cat, n = cnt.most_common(1)[0]
        autres = ", ".join(f"{c} ×{m}" for c, m in cnt.most_common()[1:3])
        groupes[cat].append((k, sum(cnt.values()), autres))
    lignes = [
        "# Correspondances commerçant → catégorie",
        "",
        f"Généré automatiquement par `fin` le {dt.date.today():%d/%m/%Y} à partir de la base (ne pas modifier hors de la section Indications).",
        "La base applique déjà tout ceci seule à l'import : ce fichier sert à **décider les cas nouveaux ou ambigus** "
        "et à vérifier ce que l'outil a appris. Ordre de priorité : Indications > règles manuelles > commerçants appris.",
        "",
        "## Indications (à la main : vous ou Claude)",
        "",
        "Une ligne par commerçant : `- LIBELLÉ → Catégorie : précision`. Quand l'utilisateur répond sur un cas ambigu, "
        "l'ajouter ici ET lancer `fin classer ID \"Catégorie\" --regle auto` (ou une regex d'enseigne).",
        "",
        DEBUT_MANUEL, manuel.rstrip("\n"), FIN_MANUEL,
        "",
        "## Règles manuelles (regex sur le libellé normalisé, minuscules sans accents)",
        "",
        "| Motif | Catégorie |", "|---|---|",
    ]
    for r in con.execute("SELECT motif, categorie FROM regles WHERE origine='manuel' ORDER BY categorie, motif"):
        lignes.append(f"| `{r['motif'].replace('|', '¦')}` | {r['categorie']} |")
    lignes += ["", "## Commerçants appris (clé commerçant · nb d'opérations · autres catégories vues)", ""]
    for cat in sorted(groupes):
        lignes.append(f"### {cat}")
        for k, n, autres in sorted(groupes[cat], key=lambda x: (-x[1], x[0])):
            lignes.append(f"- {k} · {n}" + (f" · aussi : {autres}" if autres else ""))
        lignes.append("")
    chemin.parent.mkdir(parents=True, exist_ok=True)
    chemin.write_text("\n".join(lignes), encoding="utf-8")
    return chemin


def ajouter_indication(libelle: str, categorie: str, precision: str = "", chemin: Path = FICHIER_CORRESP):
    """Ajoute la réponse de l'utilisateur à la section Indications de correspondances.md."""
    if not chemin.exists():
        return
    t = chemin.read_text(encoding="utf-8")
    if DEBUT_MANUEL not in t or FIN_MANUEL not in t:
        return
    avant, reste = t.split(DEBUT_MANUEL, 1)
    bloc, apres = reste.split(FIN_MANUEL, 1)
    lignes = [l for l in bloc.strip("\n").splitlines() if l.strip() and "(aucune pour l'instant)" not in l]
    cle = fin.cle_marchand(libelle)
    lignes = [l for l in lignes if not l.startswith(f"- {cle.upper()} →")]
    lignes.append(f"- {cle.upper()} → {categorie}" + (f" : {precision.strip()}" if precision.strip() else "")
                  + f" (utilisateur, {dt.date.today():%d/%m/%Y})")
    chemin.write_text(avant + DEBUT_MANUEL + "\n" + "\n".join(lignes) + "\n" + FIN_MANUEL + apres, encoding="utf-8")
