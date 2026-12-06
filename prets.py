"""Prêts en cours : échéancier (calculé ou importé en CSV), capital restant dû, mensualités à venir.

Un prêt = une ligne de `prets` + son échéancier dans `echeances`. Chaque ligne d'échéancier est un
événement daté :
  - deblocage : versement des fonds (montant = somme reçue) ;
  - differe   : échéance pendant un différé (intérêts payés, ou capitalisés si `capitalise`=1) ;
  - echeance  : mensualité d'amortissement (montant = capital + intérêts).
`crd` = capital restant dû après l'événement ; `courus` = intérêts capitalisables pas encore ajoutés
au capital. Dette au jour J = crd + courus de la dernière ligne datée ≤ J.
"""
from __future__ import annotations

import calendar
import csv
import datetime as dt
import io
import json
import re
import unicodedata

CAT_REMBOURSEMENT = "Remboursement de prêt"   # type Interne : la mensualité sort du compte mais ne compte pas
CAT_INTERETS = "Intérêts d'emprunt"           # type Dépense : seuls les intérêts payés comptent comme dépense
EVENEMENTS = ("deblocage", "differe", "echeance")

SCHEMA = """
CREATE TABLE IF NOT EXISTS prets(
  id INTEGER PRIMARY KEY, nom TEXT NOT NULL, preteur TEXT, motif TEXT, taux REAL,
  source TEXT, parametres TEXT, cree TEXT);
CREATE TABLE IF NOT EXISTS echeances(
  pret_id INTEGER NOT NULL REFERENCES prets(id) ON DELETE CASCADE, rang INTEGER NOT NULL,
  date TEXT NOT NULL, evenement TEXT NOT NULL, montant REAL NOT NULL DEFAULT 0,
  capital REAL NOT NULL DEFAULT 0, interets REAL NOT NULL DEFAULT 0, capitalise INTEGER NOT NULL DEFAULT 0,
  crd REAL NOT NULL, courus REAL NOT NULL DEFAULT 0, PRIMARY KEY(pret_id, rang));
CREATE INDEX IF NOT EXISTS ix_ech_date ON echeances(date);
"""


def preparer(con):
    con.executescript(SCHEMA)
    con.execute("INSERT OR IGNORE INTO categories(nom,type,budget,ordre,commentaire) VALUES(?,?,NULL,900,?)",
                (CAT_REMBOURSEMENT, "Interne", "Mensualités de prêt (le capital réduit la dette, voir l'onglet Prêts)"))
    con.execute("INSERT OR IGNORE INTO categories(nom,type,budget,ordre,commentaire) VALUES(?,?,NULL,900,?)",
                (CAT_INTERETS, "Dépense", "Part intérêts des mensualités, calculée depuis l'échéancier"))


# --------------------------------------------------------------------------- échéancier

def _ajout_mois(d: dt.date, n: int, jour: int) -> dt.date:
    t = d.year * 12 + d.month - 1 + n
    a, m = divmod(t, 12)
    return dt.date(a, m + 1, min(jour, calendar.monthrange(a, m + 1)[1]))


def calculer(montant: float, taux: float, deblocage: str, duree: int, differe: int = 0,
             type_differe: str = "total", jour: int | None = None) -> list[dict]:
    """Échéancier d'un prêt à mensualités constantes.
    duree = nombre total d'échéances mensuelles, différé compris. Différé « total » : les intérêts
    s'accumulent et sont ajoutés au capital à la fin du différé ; « partiel » : seuls les intérêts sont payés."""
    if montant <= 0 or duree <= 0 or not 0 <= differe < duree or taux < 0:
        raise ValueError("montant, durée et différé incohérents")
    if type_differe not in ("total", "partiel"):
        raise ValueError("différé : total ou partiel")
    d0 = dt.date.fromisoformat(deblocage)
    jour = jour or d0.day
    r = taux / 1200
    crd, courus = round(montant, 2), 0.0
    lignes = [{"date": d0.isoformat(), "evenement": "deblocage", "montant": crd, "capital": 0, "interets": 0,
               "capitalise": 0, "crd": crd}]
    for k in range(1, differe + 1):
        i = round(crd * r, 2)
        d = _ajout_mois(d0, k, jour).isoformat()
        if type_differe == "total":
            courus += i
            fin = k == differe
            lignes.append({"date": d, "evenement": "differe", "montant": 0, "capital": 0, "interets": i,
                           "capitalise": 1, "crd": round(crd + courus, 2) if fin else crd})
            if fin:
                crd, courus = round(crd + courus, 2), 0.0
        else:
            lignes.append({"date": d, "evenement": "differe", "montant": i, "capital": 0, "interets": i,
                           "capitalise": 0, "crd": crd})
    n = duree - differe
    mens = round(crd / n if r == 0 else crd * r / (1 - (1 + r) ** -n), 2)
    for k in range(differe + 1, duree + 1):
        i = round(crd * r, 2)
        cap = round(mens - i, 2) if k < duree else crd
        crd = round(crd - cap, 2)
        lignes.append({"date": _ajout_mois(d0, k, jour).isoformat(), "evenement": "echeance",
                       "montant": round(cap + i, 2), "capital": cap, "interets": i, "capitalise": 0, "crd": crd})
    return completer(lignes)


def _norm(s) -> str:
    s = "".join(c for c in unicodedata.normalize("NFD", str(s or "")) if unicodedata.category(c) != "Mn")
    return re.sub(r"[^a-z0-9]+", "_", s.lower()).strip("_")


def _nombre(v) -> float | None:
    s = str(v or "").strip().replace(" ", "").replace(" ", "").replace("€", "").rstrip("*")
    if not s:
        return None
    if "," in s:
        s = s.replace(".", "").replace(",", ".")
    return float(s)


def _date(v) -> str:
    s = str(v).strip()
    m = re.fullmatch(r"(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})", s)
    return (dt.date(int(m[3]), int(m[2]), int(m[1])) if m else dt.date.fromisoformat(s)).isoformat()


COLONNES = {
    "date": ("date", "date_echeance", "echeance_le"),
    "evenement": ("evenement", "type", "nature", "operation"),
    "montant": ("montant", "mensualite", "echeance", "montant_echeance", "versement"),
    "capital": ("capital", "capital_rembourse", "amortissement", "part_capital"),
    "interets": ("interets", "interet", "part_interets"),
    "capitalise": ("capitalise", "capitalises", "interets_capitalises"),
    "crd": ("capital_restant", "capital_restant_du", "crd", "restant_du", "reste_du"),
}


def lire_csv(texte: str) -> list[dict]:
    """Échéancier au format CSV (séparateur ; , ou tabulation, décimales à virgule ou point).
    Colonnes reconnues : date, evenement (deblocage / differe / echeance), montant, capital, interets,
    capitalise (1/oui ou « * » à la fin des intérêts), capital_restant. Seule `date` est obligatoire,
    plus `montant` ou `capital`."""
    texte = texte.lstrip("﻿")
    try:
        dialecte = csv.Sniffer().sniff(texte[:2048], delimiters=";,\t")
    except csv.Error:
        dialecte = csv.excel
        dialecte.delimiter = ";"
    rd = csv.reader(io.StringIO(texte), dialecte)
    entete = [_norm(c) for c in next(rd, [])]
    idx = {}
    for cle, noms in COLONNES.items():
        for i, c in enumerate(entete):
            if c in noms and cle not in idx:
                idx[cle] = i
    if "date" not in idx or not ({"montant", "capital"} & idx.keys()):
        raise ValueError("colonnes attendues : date et montant (ou capital) — voir le modèle")
    lignes = []
    for n, row in enumerate(rd, start=2):
        if not any(c.strip() for c in row):
            continue
        val = lambda k: row[idx[k]] if k in idx and idx[k] < len(row) else ""  # noqa: E731
        try:
            ev = _norm(val("evenement"))
            ev = ("deblocage" if re.search(r"debloc|realis|versement|decaiss", ev) else
                  "differe" if "differ" in ev else "echeance")
            interets = _nombre(val("interets")) or 0.0
            cap_txt = str(val("capitalise")).strip().lower()
            capitalise = cap_txt in ("1", "oui", "o", "x", "*", "true", "vrai") or str(val("interets")).strip().endswith("*")
            montant = _nombre(val("montant"))
            capital = _nombre(val("capital")) or 0.0
            if ev == "differe" and montant is None and val("capitalise") == "" and interets:
                capitalise = True          # rien de payé pendant le différé : intérêts capitalisés
            if montant is None:
                montant = 0.0 if ev == "differe" and capitalise else capital + (0 if capitalise else interets)
            lignes.append({"date": _date(val("date")), "evenement": ev, "montant": montant,
                           "capital": capital if ev == "echeance" else 0.0, "interets": interets,
                           "capitalise": int(capitalise), "crd": _nombre(val("crd"))})
        except (ValueError, TypeError) as e:
            raise ValueError(f"ligne {n} illisible : {e}") from None
    if not lignes:
        raise ValueError("échéancier vide")
    return completer(lignes)


def completer(lignes: list[dict]) -> list[dict]:
    """Trie, calcule le capital restant dû manquant et les intérêts courus non capitalisés."""
    ordre = {e: i for i, e in enumerate(EVENEMENTS)}
    lignes = sorted(lignes, key=lambda x: (x["date"], ordre[x["evenement"]]))
    crd_prec, courus = 0.0, 0.0
    for x in lignes:
        for k in ("montant", "capital", "interets"):
            x[k] = round(float(x.get(k) or 0), 2)
            if x[k] < 0:
                raise ValueError(f"montant négatif le {x['date']}")
        if x["evenement"] == "echeance" and x["capitalise"] and not x["montant"] and not x["capital"]:
            x["evenement"] = "differe"    # échéance de capitalisation : rien n'est payé
        apport = x["montant"] if x["evenement"] == "deblocage" else 0.0
        attendu = crd_prec + apport - x["capital"]
        if x.get("crd") is None:
            x["crd"] = attendu + (courus + x["interets"] if x["capitalise"] and x["evenement"] == "echeance" else 0)
        x["crd"] = round(x["crd"], 2)
        if x["capitalise"]:
            courus += x["interets"]
        saut = x["crd"] - attendu
        if saut > 0.005:                 # capitalisation : les intérêts courus passent dans le capital
            courus = max(0.0, courus - saut)
        x["courus"] = round(courus, 2) if x["crd"] > 0.005 else 0.0
        crd_prec = x["crd"]
    return lignes


# --------------------------------------------------------------------------- base

def ajouter(con, nom: str, lignes: list[dict], preteur: str = "", motif: str = "", taux: float | None = None,
            source: str = "csv", parametres: dict | None = None) -> int:
    nom = (nom or "").strip()
    if not nom:
        raise ValueError("nom du prêt manquant")
    _verifier_motif(motif)
    with con:
        cur = con.execute("INSERT INTO prets(nom,preteur,motif,taux,source,parametres,cree) VALUES(?,?,?,?,?,?,?)",
                          (nom, preteur.strip() or None, motif.strip() or None, taux, source,
                           json.dumps(parametres or {}, ensure_ascii=False), dt.datetime.now().isoformat(timespec="seconds")))
        pid = cur.lastrowid
        con.executemany("INSERT INTO echeances VALUES(?,?,?,?,?,?,?,?,?,?)",
                        [(pid, i, x["date"], x["evenement"], x["montant"], x["capital"], x["interets"],
                          x["capitalise"], x["crd"], x["courus"]) for i, x in enumerate(lignes)])
        _regle(con, pid, motif)
    return pid


def _verifier_motif(motif: str | None):
    try:
        re.compile(motif or "")
    except re.error as e:
        raise ValueError(f"motif bancaire invalide : {e}") from None


def _regle(con, pid: int, motif: str | None):
    """Prélèvements de mensualité reconnus à l'import (règle prioritaire, comme une règle manuelle)."""
    con.execute("DELETE FROM regles WHERE origine=?", (f"pret:{pid}",))
    if motif and motif.strip():
        m = motif.strip()
        m = "".join(c for c in unicodedata.normalize("NFD", m) if unicodedata.category(c) != "Mn").lower()
        # le n° de prêt figure aussi sur les déblocages : ceux-là restent des « Prêt reçu »
        m = rf"^(?!.*(realisation|deblocage|debloc\b)).*(?:{m})"
        con.execute("INSERT INTO regles(motif,compte,categorie,priorite,sure,origine) VALUES(?,NULL,?,5,1,?)",
                    (m, CAT_REMBOURSEMENT, f"pret:{pid}"))


def modifier(con, pid: int, nom: str | None = None, preteur: str | None = None, motif: str | None = None):
    with con:
        if nom is not None and nom.strip():
            con.execute("UPDATE prets SET nom=? WHERE id=?", (nom.strip(), pid))
        if preteur is not None:
            con.execute("UPDATE prets SET preteur=? WHERE id=?", (preteur.strip() or None, pid))
        if motif is not None:
            _verifier_motif(motif)
            con.execute("UPDATE prets SET motif=? WHERE id=?", (motif.strip() or None, pid))
            _regle(con, pid, motif)


def supprimer(con, pid: int):
    with con:
        con.execute("DELETE FROM echeances WHERE pret_id=?", (pid,))
        con.execute("DELETE FROM regles WHERE origine=?", (f"pret:{pid}",))
        con.execute("DELETE FROM prets WHERE id=?", (pid,))


def existe(con) -> bool:
    return con.execute("SELECT 1 FROM prets LIMIT 1").fetchone() is not None


def dette_au(con, jour: dt.date) -> float:
    """Somme des dettes de prêt au jour donné (capital restant dû + intérêts courus non capitalisés)."""
    tot = 0.0
    for r in con.execute("SELECT e.crd, e.courus FROM echeances e JOIN (SELECT pret_id, MAX(rang) rg FROM echeances "
                         "WHERE date<=? GROUP BY pret_id) d ON d.pret_id=e.pret_id AND d.rg=e.rang", (jour.isoformat(),)):
        tot += r["crd"] + r["courus"]
    return round(tot, 2)


def mensualites_futures(con, apres: dt.date) -> dict[str, float]:
    """Montants à payer par mois (AAAA-MM), échéances strictement après `apres`."""
    res: dict[str, float] = {}
    for r in con.execute("SELECT substr(date,1,7) m, SUM(montant) s FROM echeances WHERE evenement!='deblocage' "
                         "AND date>? AND montant>0 GROUP BY 1 ORDER BY 1", (apres.isoformat(),)):
        res[r["m"]] = round(r["s"], 2)
    return res


def interets_par_mois(con, jusqua: dt.date) -> dict[str, float]:
    """Intérêts réellement payés (non capitalisés) par mois, jusqu'au jour donné : la seule part
    des mensualités comptée comme dépense."""
    return {r["m"]: round(r["s"], 2) for r in con.execute(
        "SELECT substr(date,1,7) m, SUM(interets) s FROM echeances WHERE capitalise=0 AND interets>0 "
        "AND evenement!='deblocage' AND date<=? GROUP BY 1", (jusqua.isoformat(),))}


def liste(con, jour: dt.date | None = None) -> dict:
    jour = jour or dt.date.today()
    j = jour.isoformat()
    prets = []
    for p in con.execute("SELECT * FROM prets ORDER BY id"):
        lignes = [dict(r) for r in con.execute("SELECT date,evenement,montant,capital,interets,capitalise,crd,courus "
                                               "FROM echeances WHERE pret_id=? ORDER BY rang", (p["id"],))]
        passees = [x for x in lignes if x["date"] <= j]
        futures = [x for x in lignes if x["date"] > j and x["evenement"] != "deblocage" and x["montant"] > 0]
        amort = [x for x in lignes if x["evenement"] == "echeance"]
        recu = sum(x["montant"] for x in lignes if x["evenement"] == "deblocage")
        recu_a_date = sum(x["montant"] for x in passees if x["evenement"] == "deblocage")
        dernier = passees[-1] if passees else None
        dette = round(dernier["crd"] + dernier["courus"], 2) if dernier else 0.0
        interets_tot = round(sum(x["interets"] for x in lignes), 2)
        paye = round(sum(x["montant"] for x in passees if x["evenement"] != "deblocage"), 2)
        if not passees:
            phase = "à venir"
        elif dette <= 0.005 and not futures:
            phase = "remboursé"
        elif amort and amort[0]["date"] <= j:
            phase = "remboursement"
        elif any(x["evenement"] == "differe" for x in lignes):
            phase = "différé"
        else:
            phase = "en cours"
        mens = _mode([x["montant"] for x in amort])
        prets.append({
            "id": p["id"], "nom": p["nom"], "preteur": p["preteur"], "motif": p["motif"], "taux": p["taux"],
            "source": p["source"], "parametres": json.loads(p["parametres"] or "{}"),
            "phase": phase, "emprunte": round(recu, 2), "recu_a_date": round(recu_a_date, 2), "dette": dette,
            "crd": dernier["crd"] if dernier else 0.0, "courus": dernier["courus"] if dernier else 0.0,
            "interets_total": interets_tot, "cout_total": interets_tot, "deja_paye": paye,
            "reste_a_payer": round(sum(x["montant"] for x in futures), 2),
            "mensualite": mens, "premiere_mensualite": amort[0]["date"] if amort else None,
            "derniere_mensualite": amort[-1]["date"] if amort else None,
            "mensualites_restantes": sum(1 for x in futures if x["evenement"] == "echeance"),
            "prochaine": futures[0] if futures else None,
            "echeancier": lignes,
        })
    return {"jour": j, "prets": prets, "dette_totale": round(sum(p["dette"] for p in prets), 2),
            "mensualites": mensualites_futures(con, jour)}


def _mode(vals: list[float]) -> float | None:
    """Mensualité « type » : la valeur la plus fréquente (la dernière diffère souvent d'un centime)."""
    if not vals:
        return None
    compte: dict[float, int] = {}
    for v in vals:
        compte[v] = compte.get(v, 0) + 1
    return max(compte, key=lambda v: (compte[v], v))


MODELE_CSV = """date;evenement;montant;capital;interets;capitalise;capital_restant
15/09/2024;deblocage;10000,00;;;;10000,00
15/10/2024;differe;;;8,33;1;10000,00
15/11/2024;differe;;;8,33;1;10016,66
15/12/2024;echeance;437,75;429,40;8,35;0;9587,26
"""
