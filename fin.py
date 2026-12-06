#!/usr/bin/env python3
"""Mes finances : base SQLite locale, import des relevés bancaires, classement, indicateurs.

Usage : fin <commande>   (voir `fin aide`)
"""
from __future__ import annotations

import calendar
import collections
import datetime as dt
import json
import os
import re
import shutil
import sqlite3
import statistics
import sys
import unicodedata
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path

import mobile
import prets

DATA_DIR = Path(os.environ.get("FIN_DATA", Path.home() / "Documents" / "Mes finances"))
DB_PATH = DATA_DIR / "finances.db"
BACKUP_DIR = DATA_DIR / "sauvegardes"
IMPORT_DIR = DATA_DIR / "imports"

COMPTES_ACTIFS = ["Compte courant", "Livret A", "Livret Jeune", "LDD", "LEP", "Espèces / autre"]
CAT_A_CLASSER = "À classer"
CAT_INTERNE = "Virement interne"
CAT_CARTE_NON_DETAILLE = "Carte – non détaillé"
# opérations réellement connues par les relevés (hors estimations et saisies du téléphone)
SQL_RELEVE = "statut!='provisoire' AND COALESCE(source,'')!='mobile'"

MOIS_FR = {m: i for i, m in enumerate(
    ["janvier", "fevrier", "mars", "avril", "mai", "juin", "juillet", "aout",
     "septembre", "octobre", "novembre", "decembre"], 1)}

# --------------------------------------------------------------------------- utilitaires

def sans_accents(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", s) if unicodedata.category(c) != "Mn")


def norm_libelle(s: str) -> str:
    """Libellé tel que stocké : espaces normalisés."""
    return " ".join(str(s).split())


def norm_match(s: str) -> str:
    """Libellé pour la recherche de règles : minuscules, sans accents."""
    return sans_accents(norm_libelle(s)).lower()


def cle_marchand(libelle: str) -> str:
    """Identité stable d'un commerçant / émetteur : sans chiffres, identifiants ni ponctuation."""
    s = norm_match(libelle)
    s = re.sub(r"\b[0-9a-f]{16,}\b", " ", s)          # identifiants Wero
    s = re.sub(r"(?<=[a-z])\.(?=[a-z])", "", s)       # A.B.C.G -> abcg
    s = re.sub(r"[^a-z'& ]+", " ", s)            # garde B&M, H&M
    mots = [m for m in s.split() if len(m) > 1]
    return " ".join(mots)[:60]


def montant_fr(s) -> float | None:
    if s is None:
        return None
    if isinstance(s, (int, float)):
        return float(s)
    t = str(s).replace(" ", "").replace("\xa0", "").replace(" ", "").replace("€", "").replace(",", ".")
    try:
        return float(t)
    except ValueError:
        return None


def date_fr(s: str) -> dt.date | None:
    m = re.fullmatch(r"\s*(\d{2})/(\d{2})/(\d{4})\s*", str(s))
    return dt.date(int(m[3]), int(m[2]), int(m[1])) if m else None


def fin_de_mois(mois: str) -> dt.date:
    y, m = map(int, mois.split("-"))
    return dt.date(y, m, calendar.monthrange(y, m)[1])


def mois_suivant(mois: str, n: int = 1) -> str:
    y, m = map(int, mois.split("-"))
    m += n
    y += (m - 1) // 12
    m = (m - 1) % 12 + 1
    return f"{y:04d}-{m:02d}"


def flux(type_: str, montant: float) -> float:
    """Sens réel de l'argent pour le compte : + entrée, - sortie."""
    return montant if type_ in ("Revenu", "Prêt reçu") else -montant


# --------------------------------------------------------------------------- lecture xlsx (stdlib)

NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
      "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
      "rel": "http://schemas.openxmlformats.org/package/2006/relationships"}


def _col_index(ref: str) -> int:
    n = 0
    for ch in re.match(r"[A-Z]+", ref)[0]:
        n = n * 26 + ord(ch) - 64
    return n - 1


def lire_xlsx(path: Path, feuille: str | None = None) -> list[list]:
    """Renvoie les lignes (listes de valeurs) d'une feuille ; la première si `feuille` est None."""
    with zipfile.ZipFile(path) as z:
        partages = []
        if "xl/sharedStrings.xml" in z.namelist():
            for si in ET.fromstring(z.read("xl/sharedStrings.xml")).findall("m:si", NS):
                partages.append("".join(t.text or "" for t in si.iter(f"{{{NS['m']}}}t")))
        wb = ET.fromstring(z.read("xl/workbook.xml"))
        rels = ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))
        cibles = {r.get("Id"): r.get("Target") for r in rels.findall("rel:Relationship", NS)}
        feuilles = wb.find("m:sheets", NS).findall("m:sheet", NS)
        choix = feuilles[0] if feuille is None else next(s for s in feuilles if s.get("name") == feuille)
        cible = cibles[choix.get(f"{{{NS['r']}}}id")].lstrip("/")
        cible = cible if cible.startswith("xl/") else "xl/" + cible
        root = ET.fromstring(z.read(cible))
    lignes = []
    for row in root.iter(f"{{{NS['m']}}}row"):
        vals: dict[int, object] = {}
        for c in row.findall("m:c", NS):
            t = c.get("t")
            v = c.find("m:v", NS)
            if t == "s":
                val = partages[int(v.text)]
            elif t == "inlineStr":
                val = "".join(x.text or "" for x in c.iter(f"{{{NS['m']}}}t"))
            elif t in ("str", "e"):
                val = v.text if v is not None else None
            elif t == "b":
                val = v is not None and v.text == "1"
            else:
                val = None if v is None else float(v.text)
            vals[_col_index(c.get("r"))] = val
        idx = int(row.get("r")) - 1
        while len(lignes) < idx:
            lignes.append([])
        lignes.append([vals.get(i) for i in range(max(vals) + 1)] if vals else [])
    return lignes


# --------------------------------------------------------------------------- base

SCHEMA = """
CREATE TABLE IF NOT EXISTS categories(
  nom TEXT PRIMARY KEY, type TEXT NOT NULL, budget REAL, ordre INTEGER, commentaire TEXT);
CREATE TABLE IF NOT EXISTS operations(
  id INTEGER PRIMARY KEY, date TEXT NOT NULL, compte TEXT NOT NULL, libelle TEXT NOT NULL,
  montant REAL NOT NULL, type TEXT NOT NULL, categorie TEXT NOT NULL,
  statut TEXT NOT NULL DEFAULT 'ok',      -- ok | a_classer | provisoire | manuel (saisie mobile en attente du relevé)
  suggestion TEXT, periode_carte TEXT, source TEXT, note TEXT, cle TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS ix_ops_date ON operations(date);
CREATE INDEX IF NOT EXISTS ix_ops_cle ON operations(cle);
CREATE TABLE IF NOT EXISTS soldes(
  date TEXT NOT NULL, compte TEXT NOT NULL, solde REAL NOT NULL, source TEXT,
  PRIMARY KEY(date, compte));
CREATE TABLE IF NOT EXISTS regles(
  id INTEGER PRIMARY KEY, motif TEXT NOT NULL, compte TEXT, categorie TEXT NOT NULL,
  priorite INTEGER NOT NULL DEFAULT 100, sure INTEGER NOT NULL DEFAULT 1, origine TEXT);
CREATE TABLE IF NOT EXISTS params(cle TEXT PRIMARY KEY, valeur TEXT);
CREATE TABLE IF NOT EXISTS imports(
  id INTEGER PRIMARY KEY, quand TEXT, fichier TEXT, periode TEXT,
  ajoutees INTEGER, doublons INTEGER, a_classer INTEGER);
"""

_AUJ = dt.date.today()
_CE_MOIS = f"{_AUJ:%Y-%m}"
PARAMS_DEFAUT = {
    "debut_suivi": _CE_MOIS,          # reculé automatiquement au mois de la plus ancienne opération importée
    "pret_total": "0",                # prêt étudiant éventuel (0 = aucun)
    "pret_ajustement": "0",           # part du prêt versée directement à l'école (non vue sur le compte)
    "reference_hors_scolarite": "0",  # train de vie mensuel avant le plan d'économies (0 = non défini)
    "debut_plan": _CE_MOIS,
    "reserve_mois": "3",
    "coussin_courant": "300",
    "categorie_scolarite": "Frais de scolarité",
    "fenetre_rythme": "6",
    "scolarite_mensualite": "0",      # simulateur : mensualité de scolarité attendue (0 = aucune)
    "scolarite_derniere": _CE_MOIS,   # simulateur : mois de la dernière mensualité
    "date_cible": f"{_AUJ.year + 1}-{_AUJ.month:02d}",   # simulateur : tenir sans découvert jusqu'à ce mois
}

# Catégories de départ d'une base neuve (nom, type, budget mensuel ou None). Modifiables dans Réglages.
CATEGORIES_DEFAUT = [
    ("Logement & charges", "Dépense", None),
    ("Courses alimentaires", "Dépense", None),
    ("Restaurants & fast-food", "Dépense", None),
    ("Transport & déplacements", "Dépense", None),
    ("Téléphone & internet", "Dépense", None),
    ("Abonnements numériques & jeux", "Dépense", None),
    ("Achats en ligne", "Dépense", None),
    ("Shopping, vêtements & équipement", "Dépense", None),
    ("Bars, sorties & soirées", "Dépense", None),
    ("Santé", "Dépense", None),
    ("Vie étudiante & associations", "Dépense", None),
    ("Distributeurs & petites conso", "Dépense", None),
    ("Tabac", "Dépense", None),
    ("Retraits d'espèces", "Dépense", None),
    ("Virements émis", "Dépense", None),
    ("Frais bancaires & agios", "Dépense", None),
    ("Frais de scolarité", "Dépense", None),
    ("Divers", "Dépense", None),
    ("Salaire", "Revenu", None),
    ("Aides (CAF, bourse…)", "Revenu", None),
    ("Aides de proches (famille, amis)", "Revenu", None),
    ("Virements reçus", "Revenu", None),
    ("Remboursements (santé, achats, ventes)", "Revenu", None),
    ("Intérêts", "Revenu", None),
    ("Prêt étudiant (déblocage)", "Prêt reçu", None),
]

# Règles de base (motif = regex sur le libellé normalisé sans accents).
# sure=0 : la catégorie n'est qu'une suggestion, l'opération part dans « À classer ».
REGLES_BASE = [
    # Astuce : pour que les virements entre VOS comptes soient ignorés, ajoutez une règle à votre nom :
    #   python fin.py classer ID "Virement interne" --regle "prenom nom"
    (r"prelevement carte - depenses carte", "Compte courant", CAT_INTERNE, 10, 1),
    (r"realisation de pret|deblocage (de )?pret", None, "Prêt étudiant (déblocage)", 20, 1),
    (r"interets crediteurs", None, "Intérêts", 20, 1),
    (r"caf|crous.*bourse|bourse", "Compte courant", "Aides (CAF, bourse…)", 40, 1),
    (r"salaire|paie|paye", "Compte courant", "Salaire", 50, 0),
    (r"offre premium|frais irreg|interets debiteurs|cotisation carte|commission|frais de tenue", None,
     "Frais bancaires & agios", 50, 1),
    (r"^virement en votre faveur - .*(groupama|msa|cpam|ameli|mutuelle|mangopay|vinted|rembours|rbt)",
     "Compte courant", "Remboursements (santé, achats, ventes)", 60, 0),
    (r"loyer|crous|foncia|nexity|edf|engie|eau de|veolia|assurance habitation", None,
     "Logement & charges", 60, 0),
    (r"free mobile|free|sfr|orange|bouygues|sosh|red by sfr|b ?& ?you", None,
     "Téléphone & internet", 65, 1),
    (r"retrait au distributeur|retrait dab", None, "Retraits d'espèces", 60, 1),
    (r"tabac", None, "Tabac", 60, 1),
    (r"^virement emis", "Compte courant", "Virements émis", 90, 0),
    (r"^virement en votre faveur", "Compte courant", "Virements reçus", 90, 0),
    # commerces (carte) : enseignes connues
    (r"carrefour|auchan|leclerc|intermarche|lidl|aldi|super u|hyper u|u express|monoprix|franprix"
     r"|casino|biocoop|netto|spar|picard|naturalia|grand frais|coop", "Carte",
     "Courses alimentaires", 70, 1),
    (r"amazon prime|apple\.com|google|netflix|spotify|deezer|disney|canal\+|steam|playstation|xbox|nintendo"
     r"|supercell|openai|chatgpt|anthropic|claude\.ai|patreon|youtube|twitch|crunchyroll", "Carte",
     "Abonnements numériques & jeux", 70, 1),
    (r"amazon|temu|aliexpress|shein|cdiscount|wish\.com|ebay", "Carte", "Achats en ligne", 72, 1),
    (r"burger king|mcdonald|mc ?do|kfc|quick|subway|tacos|domino|pizza|sushi|kebab|creperie"
     r"|brasserie|restaurant|resto|boul(\.|angerie)|deliveroo|uber ?eats|just ?eat|bistro|cafe|snack", "Carte",
     "Restaurants & fast-food", 75, 1),
    (r"sncf|eurostar|ouigo|navigo|ratp|stib|tisseo|irigo|blablacar|uber|bolt|flixbus|lime"
     r"|total ?energies|shell|esso|avia|peage|autoroute|sanef|aprr|vinci|parking|indigo"
     r"|trainline|transavia|easyjet|ryanair|air france", "Carte", "Transport & déplacements", 75, 1),
    (r"bar|pub|delirium|brewdog|biere|beer|tavern|cave a|club|discotheque", "Carte",
     "Bars, sorties & soirées", 76, 1),
    (r"pharmacie|pharma|docteur|dr|medecin|doctolib|dentiste|opticien|laboratoire|hopital", "Carte",
     "Santé", 76, 1),
    (r"decathlon|zara|h ?& ?m|kiabi|uniqlo|primark|celio|jules|bershka|pull ?& ?bear|action"
     r"|ikea|leroy merlin|gifi|normal|fnac|darty|vinted|sephora|nocibe", "Carte",
     "Shopping, vêtements & équipement", 77, 1),
    (r"selecta|distributeur|vending", "Carte", "Distributeurs & petites conso", 77, 1),
    (r"bde|helloasso|hello asso|weezevent|lydia|billetweb|shotgun", "Carte",
     "Vie étudiante & associations", 78, 0),
]
VERSION_REGLES = "1"


def connect() -> sqlite3.Connection:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    con.executescript(SCHEMA)
    mobile.preparer(con)
    if "question" not in {r[1] for r in con.execute("PRAGMA table_info(operations)")}:
        con.execute("ALTER TABLE operations ADD COLUMN question TEXT")   # question posée à l'utilisateur (onglet À classer)
    for k, v in PARAMS_DEFAUT.items():
        con.execute("INSERT OR IGNORE INTO params VALUES(?,?)", (k, v))
    v = con.execute("SELECT valeur FROM params WHERE cle='version_regles'").fetchone()
    if not v or v[0] != VERSION_REGLES:   # règles de base mises à jour avec le code
        con.execute("DELETE FROM regles WHERE origine='base'")
        con.execute("INSERT OR REPLACE INTO params VALUES('version_regles', ?)", (VERSION_REGLES,))
        con.executemany("INSERT INTO regles(motif,compte,categorie,priorite,sure,origine) VALUES(?,?,?,?,?,'base')",
                        REGLES_BASE)
    for nom, typ in ((CAT_A_CLASSER, "Dépense"), (CAT_INTERNE, "Interne"), (CAT_CARTE_NON_DETAILLE, "Dépense")):
        con.execute("INSERT OR IGNORE INTO categories(nom,type,budget,ordre) VALUES(?,?,0,999)", (nom, typ))
    if not con.execute("SELECT COUNT(*) FROM categories WHERE ordre<999").fetchone()[0]:   # base neuve
        con.executemany("INSERT OR IGNORE INTO categories(nom,type,budget,ordre) VALUES(?,?,?,?)",
                        [(n, t, b, i) for i, (n, t, b) in enumerate(CATEGORIES_DEFAUT)])
    prets.preparer(con)     # après les catégories par défaut (sinon la base ne paraît plus neuve)
    con.commit()
    return con


def comptes_actifs(con) -> list[str]:
    """Comptes suivis : la liste de base + tout compte dont un solde a été relevé (autre banque, autre livret…)."""
    vus = [r[0] for r in con.execute("SELECT DISTINCT compte FROM soldes ORDER BY compte")]
    return COMPTES_ACTIFS + [c for c in vus if c not in COMPTES_ACTIFS and c not in ("Encours carte", "Carte")]


def params(con) -> dict:
    return {r["cle"]: r["valeur"] for r in con.execute("SELECT * FROM params")}


def types_categories(con) -> dict[str, str]:
    return {r["nom"]: r["type"] for r in con.execute("SELECT nom,type FROM categories")}


def cle_op(date: str, compte: str, libelle: str, flux_: float) -> str:
    return f"{date}|{compte}|{norm_match(libelle)[:100]}|{flux_:.2f}"


def sauvegarder(con, motif: str) -> Path:
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    dest = BACKUP_DIR / f"finances_{dt.datetime.now():%Y%m%d-%H%M%S}_{motif}.db"
    dst = sqlite3.connect(dest)
    con.backup(dst)
    dst.close()
    anciennes = sorted(BACKUP_DIR.glob("finances_*.db"))[:-30]
    for f in anciennes:
        f.unlink()
    return dest


# --------------------------------------------------------------------------- classement

class Classeur:
    def __init__(self, con):
        self.types = types_categories(con)
        self.regles = [dict(r) for r in con.execute(
            "SELECT * FROM regles ORDER BY (origine='manuel') DESC, priorite, id")]
        for r in self.regles:
            r["rx"] = re.compile(r["motif"])
            # les règles de prêt (mensualités) passent avec les règles manuelles, avant la mémoire
            r["manuelle"] = r["origine"] == "manuel" or (r["origine"] or "").startswith("pret:")
        # mémoire : catégorie majoritaire par commerçant, sur les opérations validées
        compteur: dict[tuple, collections.Counter] = collections.defaultdict(collections.Counter)
        premier_mot: dict[str, collections.Counter] = collections.defaultdict(collections.Counter)
        for o in con.execute("SELECT compte, libelle, categorie FROM operations WHERE statut='ok' "
                             "AND COALESCE(source,'')!='mobile' AND categorie NOT IN (?,?)", (CAT_CARTE_NON_DETAILLE, CAT_A_CLASSER)):
            k = cle_marchand(o["libelle"])
            compteur[(o["compte"], k)][o["categorie"]] += 1
            if k:
                premier_mot[k.split()[0]][o["categorie"]] += 1
        self.memoire = compteur
        self.premier_mot = premier_mot
        large: dict[tuple, collections.Counter] = collections.defaultdict(collections.Counter)
        for (compte, k), c in compteur.items():
            large[(compte, " ".join(k.split()[:10]))].update(c)
        self.memoire_large = large

    def _regle(self, compte: str, lib: str, manuelles: bool):
        for r in self.regles:
            if r["manuelle"] != manuelles:
                continue
            if r["compte"] and r["compte"] != compte:
                continue
            if r["rx"].search(lib):
                return r
        return None

    def classer(self, compte: str, libelle: str) -> tuple[str, str, str | None]:
        """Renvoie (catégorie, statut, suggestion)."""
        lib = norm_match(libelle)
        r = self._regle(compte, lib, manuelles=True)
        if r:
            return r["categorie"], "ok", None
        c = self.memoire.get((compte, cle_marchand(libelle)))
        if c:
            cat, n = c.most_common(1)[0]
            if n / sum(c.values()) >= 0.75:
                return cat, "ok", None
        if not c:
            c = self.memoire_large.get((compte, " ".join(cle_marchand(libelle).split()[:10])))
            if c:
                cat, n = c.most_common(1)[0]
                if n / sum(c.values()) >= 0.75 and sum(c.values()) >= 2:
                    return cat, "ok", None
        r = self._regle(compte, lib, manuelles=False)
        if r and r["sure"]:
            return r["categorie"], "ok", None
        if r:
            return CAT_A_CLASSER, "a_classer", r["categorie"]
        if c:
            return CAT_A_CLASSER, "a_classer", c.most_common(1)[0][0]
        k = cle_marchand(libelle)
        if k:
            pm = self.premier_mot.get(k.split()[0])
            if pm and sum(pm.values()) >= 2:
                cat, n = pm.most_common(1)[0]
                if n / sum(pm.values()) >= 0.8:
                    return CAT_A_CLASSER, "a_classer", cat
        return CAT_A_CLASSER, "a_classer", None

    def type_de(self, categorie: str, flux_: float) -> str:
        if categorie == CAT_A_CLASSER:
            return "Revenu" if flux_ > 0 else "Dépense"
        return self.types.get(categorie, "Dépense")


def montant_pour(type_: str, flux_: float) -> float:
    """Montant stocké : positif dans le sens normal du type (un remboursement d'achat = dépense négative)."""
    if type_ == "Interne":
        return flux_
    return flux_ if type_ in ("Revenu", "Prêt reçu") else -flux_


# --------------------------------------------------------------------------- import export CIC

def parser_export(path: Path) -> dict:
    lignes = lire_xlsx(path)
    res = {"telechargement": None, "operations": [], "soldes": [], "encours": [], "periodes_carte": set(),
           "encours_detaille": []}   # montants d'encours détaillés pas encore débités (export « Cartes encours »)
    compte = None
    periode = None
    colonnes = None
    for row in lignes:
        cells = [c for c in row]
        textes = [str(c) for c in cells if c is not None]
        if not textes:
            continue
        t0 = str(cells[0]) if cells and cells[0] is not None else ""
        if t0.startswith("Téléchargement du"):
            res["telechargement"] = date_fr(t0.split("du", 1)[1])
            continue
        # entêtes de comptes
        if " n° " in t0 or t0.strip().startswith("carte n°"):
            if "*" in t0:
                compte, periode = "Carte", None
            elif "Compte de Dépôt" in t0 or "Compte courant" in t0:
                compte = "Compte courant"
            elif "Livret Jeune" in t0:
                compte = "Livret Jeune"
            elif "LDD" in t0 or "Développement Durable" in t0:
                compte = "LDD"
            else:
                compte = re.split(r"\s+(carte )?n°", t0)[0].strip()
            colonnes = None
            continue
        joint = " | ".join(textes)
        m = re.search(r"Solde au (\d{2}/\d{2}/\d{4})", joint)
        if m and compte:
            idx = next(i for i, c in enumerate(cells) if c is not None and "Solde au" in str(c))
            val = next((montant_fr(c) for c in cells[idx + 1:] if montant_fr(c) is not None), None)
            if val is not None:
                res["soldes"].append((date_fr(m[1]), compte, val))
            continue
        m = re.search(r"Encours sur \d+ carte\(s\) débité\(s\) en (\w+)", joint)
        if m:
            idx = next(i for i, c in enumerate(cells) if c is not None and "Encours sur" in str(c))
            val = next((montant_fr(c) for c in cells[idx + 1:] if montant_fr(c) is not None), None)
            mois_n = MOIS_FR.get(sans_accents(m[1].lower()))
            if val is not None and mois_n:
                res["encours"].append((mois_n, val))
            continue
        m = re.match(r"Encours débité le (\d{1,2}) (\S+) (\d{4})", t0)
        if m:
            compte = "Carte"
            mois_n = MOIS_FR[sans_accents(m[2].lower())]
            periode = f"{int(m[3]):04d}-{mois_n:02d}"
            res["periodes_carte"].add(periode)
            # débit encore à venir : ce montant reste à déduire du disponible (« Encours carte »)
            debit = dt.date(int(m[3]), mois_n, int(m[1]))
            val = next((montant_fr(c) for c in cells[1:] if montant_fr(c) is not None), None)
            if val is not None and res["telechargement"] and debit > res["telechargement"]:
                res["encours_detaille"].append(val)
            colonnes = None
            continue
        if t0 in ("Date d'opération", "Date"):
            entetes = [str(c) if c is not None else "" for c in cells]
            colonnes = {
                "date": 0,
                "lib": entetes.index("Libellé"),
                "deb": entetes.index("Débit euros"),
                "cred": entetes.index("Crédit euros"),
            }
            continue
        d = date_fr(t0) if t0 else None
        if d and colonnes and compte:
            def cell(i):
                return cells[i] if i < len(cells) else None
            deb = montant_fr(cell(colonnes["deb"])) or 0.0
            cred = montant_fr(cell(colonnes["cred"])) or 0.0
            res["operations"].append({
                "date": d, "compte": compte, "libelle": norm_libelle(cell(colonnes["lib"]) or ""),
                "flux": round(cred - deb, 2), "periode_carte": periode if compte == "Carte" else None})
    return res


def importer(con, path: Path, simuler: bool = False) -> dict:
    path = Path(path)
    data = parser_export(path)
    if not data["operations"] and not data["soldes"]:
        raise ValueError("Aucune opération reconnue. Ce lecteur comprend l'export « Toutes mes opérations » (.xlsx) du CIC ; pour une autre banque, voir le tutoriel de l'onglet Import (un agent de codage peut ajouter votre format).")
    if not simuler:
        sauvegarder(con, "avant-import")
    cl = Classeur(con)
    source = f"import:{path.name}"
    existant = collections.Counter(r["cle"] for r in con.execute("SELECT cle FROM operations"))
    dans_fichier: collections.Counter = collections.Counter()
    ajout, flux_ajout, doublons, a_classer = [], [], 0, 0
    for o in data["operations"]:
        d = o["date"].isoformat()
        k = cle_op(d, o["compte"], o["libelle"], o["flux"])
        dans_fichier[k] += 1
        if dans_fichier[k] <= existant[k]:
            doublons += 1
            continue
        cat, statut, sugg = cl.classer(o["compte"], o["libelle"])
        typ = cl.type_de(cat, o["flux"])
        if statut == "a_classer":
            a_classer += 1
        ajout.append((d, o["compte"], o["libelle"], round(montant_pour(typ, o["flux"]), 2), typ, cat,
                      statut, sugg, o["periode_carte"], source, k))
        flux_ajout.append(o["flux"])
    # saisies du téléphone retrouvées dans le relevé → remplacées par la ligne de la banque
    rappro = mobile.rapprocher(con, ajout, flux_ajout)
    a_classer = sum(1 for t in ajout if t[6] == "a_classer")
    deduit_mobile = 0.0
    # encours carte non encore débité -> opération provisoire (remplacée dès que le détail arrive)
    tel = data["telechargement"] or dt.date.today()
    provisoires = []
    for mois_n, val in data["encours"]:
        annee = tel.year + (1 if mois_n < tel.month - 6 else 0)
        per = f"{annee:04d}-{mois_n:02d}"
        if per in data["periodes_carte"] or abs(val) < 0.005:
            continue
        # l'encours couvre les achats depuis le dernier achat carte détaillé jusqu'au jour de l'export :
        # on le répartit au prorata des jours sur chaque mois concerné
        dernier = max([o["date"] for o in data["operations"] if o["compte"] == "Carte"] +
                      [dt.date.fromisoformat(r[0]) for r in con.execute(
                          "SELECT MAX(date) FROM operations WHERE compte='Carte' AND statut='ok'") if r[0]],
                      default=tel.replace(day=1) - dt.timedelta(days=1))
        debut = min(dernier + dt.timedelta(days=1), tel)
        jours = (tel - debut).days + 1
        morceaux = collections.Counter()
        for i in range(jours):
            morceaux[f"{debut + dt.timedelta(days=i):%Y-%m}"] += 1
        total = round(-val, 2)
        # achats carte déjà saisis sur le téléphone dans cette période : déjà comptés, on les retire de l'estimation
        saisi = 0.0 if deduit_mobile else min(total, mobile.carte_dans_fenetre(rappro.get("restantes", []), debut, tel))
        deduit_mobile += saisi
        total = round(total - saisi, 2)
        reste = total
        for n, (m, nj) in enumerate(sorted(morceaux.items())):
            part = reste if n == len(morceaux) - 1 else round(total * nj / jours, 2)
            reste = round(reste - part, 2)
            jour_op = tel if m == f"{tel:%Y-%m}" else fin_de_mois(m)
            lib = (f"Encours carte débité en {per} : achats du {max(debut, dt.date.fromisoformat(m + '-01')):%d/%m}"
                   f" au {min(tel, fin_de_mois(m)):%d/%m} (provisoire, {nj}/{jours} j"
                   + (f", hors {saisi:.2f} € saisis sur le téléphone" if saisi else "") + ")")
            provisoires.append((jour_op.isoformat(), "Carte", lib, part, "Dépense", CAT_CARTE_NON_DETAILLE,
                                "provisoire", None, per, source, f"provisoire|{per}|{m}"))
    resume = {
        "fichier": path.name, "telechargement": tel.isoformat(),
        "lues": len(data["operations"]), "ajoutees": len(ajout), "doublons": doublons,
        "a_classer": a_classer, "soldes": [(d.isoformat(), c, v) for d, c, v in data["soldes"]],
        "periodes_carte": sorted(data["periodes_carte"]),
        "provisoires": sorted({p[8]: round(sum(q[3] for q in provisoires if q[8] == p[8]), 2)
                               for p in provisoires}.items()),
        "provisoires_detail": [(p[0], p[3]) for p in provisoires],
        "mobile_retrouvees": rappro["detail"],
        "mobile_deduit_encours": round(deduit_mobile, 2),
        "periode": (min((o["date"] for o in data["operations"]), default=tel).isoformat(),
                    max((o["date"] for o in data["operations"]), default=tel).isoformat()),
    }
    if simuler:
        return resume
    with con:
        # le détail d'une période carte remplace l'éventuel encours provisoire
        for per in data["periodes_carte"]:
            con.execute("DELETE FROM operations WHERE statut='provisoire' AND periode_carte=?", (per,))
        for p in provisoires:
            con.execute("DELETE FROM operations WHERE statut='provisoire' AND periode_carte=?", (p[8],))
        sql = ("INSERT INTO operations(date,compte,libelle,montant,type,categorie,statut,suggestion,"
               "periode_carte,source,cle) VALUES(?,?,?,?,?,?,?,?,?,?,?)")
        con.executemany(sql, ajout + provisoires)
        con.executemany("DELETE FROM operations WHERE id=? AND source='mobile'", [(i,) for i in rappro["supprimer"]])
        con.executemany("UPDATE operations SET note=COALESCE(note, ?) WHERE cle=?",
                        [(n, k) for k, n in rappro["notes"].items()])
        for d, c, v in data["soldes"]:
            con.execute("INSERT OR REPLACE INTO soldes VALUES(?,?,?,?)", (d.isoformat(), c, v, source))
        if data["soldes"]:  # encours carte à débiter (0 si l'export n'en mentionne pas)
            con.execute("INSERT OR REPLACE INTO soldes VALUES(?,?,?,?)",
                        (tel.isoformat(), "Encours carte", round(-sum(abs(v) for _, v in data["encours"])
                                                                  - sum(abs(v) for v in data["encours_detaille"]), 2), source))
        if ajout:
            plus_ancien = min(a[0] for a in ajout)[:7]
            con.execute("UPDATE params SET valeur=? WHERE cle='debut_suivi' AND valeur>?", (plus_ancien, plus_ancien))
        con.execute("INSERT INTO imports(quand,fichier,periode,ajoutees,doublons,a_classer) VALUES(?,?,?,?,?,?)",
                    (dt.datetime.now().isoformat(timespec="seconds"), path.name,
                     "→".join(resume["periode"]), len(ajout), doublons, a_classer))
    IMPORT_DIR.mkdir(parents=True, exist_ok=True)
    try:
        shutil.copy2(path, IMPORT_DIR / f"{tel.isoformat()}_{path.name}")
    except shutil.SameFileError:
        pass
    import suivi
    resume["rapports"] = suivi.rafraichir_rapports(con, apres_import=True)
    return resume


def reclasser(con, ids: list[int], categorie: str, regle: str | None = None, similaires: bool = True) -> dict:
    """Classe des opérations ; `regle` = motif regex à mémoriser (ou 'auto' pour le commerçant)."""
    types = types_categories(con)
    if categorie not in types:
        raise ValueError(f"Catégorie inconnue : {categorie}")
    typ = types[categorie]
    faites = set()
    motifs = []
    with con:
        for i in ids:
            o = con.execute("SELECT * FROM operations WHERE id=?", (i,)).fetchone()
            if not o:
                raise ValueError(f"Opération {i} introuvable")
            f = flux(o["type"], o["montant"]) if o["type"] != "Interne" else o["montant"]
            con.execute("UPDATE operations SET categorie=?, type=?, montant=?, suggestion=NULL, "
                        "statut=CASE WHEN statut='manuel' THEN 'manuel' ELSE 'ok' END "   # saisie mobile : reste en attente
                        "WHERE id=?", (categorie, typ, round(montant_pour(typ, f), 2), i))
            faites.add(i)
            if regle and o["source"] != "mobile":   # un libellé tapé au téléphone n'est pas un commerçant bancaire
                motif = re.escape(cle_marchand(o["libelle"])) if regle == "auto" else regle
                if motif:
                    re.compile(motif)
                    motifs.append((motif, o["compte"]))
        for motif, compte in dict.fromkeys(motifs):
            if not con.execute("SELECT 1 FROM regles WHERE motif=? AND compte IS ? AND origine='manuel'",
                               (motif, compte)).fetchone():
                con.execute("INSERT INTO regles(motif,compte,categorie,priorite,sure,origine) "
                            "VALUES(?,?,?,10,1,'manuel')", (motif, compte, categorie))
            else:
                con.execute("UPDATE regles SET categorie=? WHERE motif=? AND compte IS ? AND origine='manuel'",
                            (categorie, motif, compte))
    autres = 0
    if similaires:
        autres = appliquer_classement(con)
    return {"classees": len(faites), "reclassees_auto": autres}


def appliquer_classement(con) -> int:
    """Re-passe les opérations « à classer » dans le classeur (après une nouvelle règle / un nouvel exemple)."""
    cl = Classeur(con)
    n = 0
    with con:
        for o in con.execute("SELECT * FROM operations WHERE statut='a_classer'").fetchall():
            f = flux(o["type"], o["montant"])
            cat, statut, sugg = cl.classer(o["compte"], o["libelle"])
            if statut == "ok":
                typ = cl.type_de(cat, f)
                con.execute("UPDATE operations SET categorie=?, type=?, montant=?, statut='ok', suggestion=NULL "
                            "WHERE id=?", (cat, typ, round(montant_pour(typ, f), 2), o["id"]))
                n += 1
            elif sugg != o["suggestion"]:
                con.execute("UPDATE operations SET suggestion=? WHERE id=?", (sugg, o["id"]))
    return n


# --------------------------------------------------------------------------- soldes

def solde_au(con, compte: str, jour: dt.date) -> float | None:
    """Solde d'un compte à une date : relevé du jour, sinon recalcul à rebours depuis le relevé
    importé suivant (l'import contient toutes les opérations, virements internes compris),
    sinon dernier relevé connu + opérations depuis."""
    j = jour.isoformat()
    apres = con.execute("SELECT date, solde, source FROM soldes WHERE compte=? AND date>=? ORDER BY date LIMIT 1",
                        (compte, j)).fetchone()
    avant = con.execute("SELECT date, solde FROM soldes WHERE compte=? AND date<=? ORDER BY date DESC LIMIT 1",
                        (compte, j)).fetchone()
    if compte == "Encours carte":
        r = avant or apres
        return r["solde"] if r else None
    if apres and apres["date"] == j:
        return apres["solde"]

    def somme(d1, d2):  # flux des opérations du compte dans ]d1, d2]
        tot = 0.0
        for o in con.execute("SELECT type, montant FROM operations WHERE compte=? AND date>? AND date<=? "
                             "AND statut!='provisoire'", (compte, d1, d2)):
            tot += o["montant"] if o["type"] == "Interne" else flux(o["type"], o["montant"])
        return tot

    if apres and (str(apres["source"]).startswith("import:") or not avant):
        return round(apres["solde"] - somme(j, apres["date"]), 2)
    if avant:
        return round(avant["solde"] + somme(avant["date"], j), 2)
    return None


def tableau_de_bord(con, mois: str | None = None) -> dict:
    P = params(con)
    scol = P["categorie_scolarite"]
    ref = float(P["reference_hors_scolarite"])
    cats = [dict(r) for r in con.execute("SELECT * FROM categories ORDER BY ordre, nom")]
    budget_hors_scol = sum(c["budget"] or 0 for c in cats if c["type"] == "Dépense" and c["nom"] != scol)
    derniere = con.execute(f"SELECT MAX(date) FROM operations WHERE {SQL_RELEVE}").fetchone()[0]
    derniere = dt.date.fromisoformat(derniere) if derniere else dt.date.today()
    dernier_mois = f"{derniere:%Y-%m}"
    # par défaut : le dernier mois terminé (le mois en cours reste consultable avec ›)
    mois = mois or (dernier_mois if derniere == fin_de_mois(dernier_mois) else mois_suivant(dernier_mois, -1))
    debut = P["debut_suivi"]

    # agrégats mensuels
    agg = collections.defaultdict(lambda: collections.defaultdict(float))
    for r in con.execute("SELECT substr(date,1,7) m, type, categorie, SUM(montant) s FROM operations "
                         "WHERE type IN ('Revenu','Dépense','Prêt reçu') GROUP BY 1,2,3"):
        agg[r["m"]][(r["type"], r["categorie"])] += r["s"]
    for m_, v in prets.interets_par_mois(con, derniere).items():   # part intérêts des mensualités de prêt
        agg[m_][("Dépense", prets.CAT_INTERETS)] += v
    avec_prets = prets.existe(con)
    liste_mois = []
    m = debut
    fin = max(dernier_mois, mois)
    while m <= fin:
        liste_mois.append(m)
        m = mois_suivant(m)

    def resume_mois(m):
        a = agg.get(m, {})
        rev = sum(v for (t, _), v in a.items() if t == "Revenu")
        dep = sum(v for (t, _), v in a.items() if t == "Dépense")
        sc = a.get(("Dépense", scol), 0.0)
        pret = sum(v for (t, _), v in a.items() if t == "Prêt reçu")
        interets = a.get(("Dépense", prets.CAT_INTERETS), 0.0)
        return {"mois": m, "revenus": round(rev, 2), "depenses": round(dep, 2), "scolarite": round(sc, 2),
                "hors_scolarite": round(dep - sc, 2), "pret": round(pret, 2), "solde": round(rev - dep, 2),
                "solde_train_de_vie": round(rev - (dep - sc), 2), "budget": round(budget_hors_scol, 2),
                "interets_pret": round(interets, 2)}

    serie = [resume_mois(m) for m in liste_mois]
    idx = liste_mois.index(mois) if mois in liste_mois else len(liste_mois) - 1
    courant = serie[idx]
    mois_complet = not (mois == dernier_mois and derniere < fin_de_mois(mois))
    precedents = [s for s in serie[max(0, idx - 3):idx]]

    # soldes / patrimoine
    def bilan(jour: dt.date):
        comptes = {c: solde_au(con, c, jour) for c in comptes_actifs(con) + ["Encours carte"]}
        actifs = sum(v or 0 for c, v in comptes.items() if c != "Encours carte")
        encours = comptes["Encours carte"] or 0.0
        if avec_prets:    # dette réelle d'après les échéanciers (capital restant dû + intérêts courus)
            pret = prets.dette_au(con, jour)
        else:
            pret = con.execute("SELECT COALESCE(SUM(montant),0) FROM operations WHERE type='Prêt reçu' AND date<=?",
                               (jour.isoformat(),)).fetchone()[0] + float(P["pret_ajustement"])
        epargne = sum(v or 0 for c, v in comptes.items() if c not in ("Compte courant", "Encours carte"))
        return {"comptes": {k: (round(v, 2) if v is not None else None) for k, v in comptes.items()},
                "actifs": round(actifs, 2), "disponible": round(actifs + encours, 2), "epargne": round(epargne, 2),
                "pret_recu": round(pret, 2), "patrimoine_net": round(actifs + encours - pret, 2)}

    patrimoine = []
    for m in liste_mois:
        j = min(fin_de_mois(m), derniere) if m == dernier_mois else fin_de_mois(m)
        if m > dernier_mois:
            continue
        b = bilan(j)
        patrimoine.append({"mois": m, "date": j.isoformat(), **{k: b[k] for k in
                           ("disponible", "actifs", "epargne", "patrimoine_net", "pret_recu")},
                           "courant": b["comptes"]["Compte courant"]})
    jour_bilan = min(fin_de_mois(mois), derniere)
    b = bilan(jour_bilan)

    # rythme : moyenne des N derniers mois complets (N = fenetre_rythme)
    n_fen = int(P.get("fenetre_rythme", 6))
    complets = [s for s in serie if s["mois"] < dernier_mois or derniere == fin_de_mois(dernier_mois)]
    complets = [s for s in complets if s["mois"] <= mois][-n_fen:]
    moy_hors = statistics.fmean([s["hors_scolarite"] for s in complets]) if complets else 0
    moy_rev = statistics.fmean([s["revenus"] for s in complets]) if complets else 0
    moy_dep = statistics.fmean([s["depenses"] - s["interets_pret"] for s in complets]) if complets else 0
    deficit_total = moy_dep - moy_rev                     # ce qui vide le compte, scolarité comprise
    pm = {p["mois"]: p["patrimoine_net"] for p in patrimoine}
    variations = [pm[s["mois"]] - pm[mois_suivant(s["mois"], -1)] for s in complets
                  if s["mois"] in pm and mois_suivant(s["mois"], -1) in pm]
    perte_mensuelle = round(statistics.fmean(variations), 2) if variations else None
    autonomie_mois = b["disponible"] / moy_hors if moy_hors > 0 else None
    epuisement = None
    mensualites = prets.mensualites_futures(con, jour_bilan) if avec_prets else {}
    if b["disponible"] > 0 and (deficit_total > 0 or mensualites):
        # mois par mois : déficit moyen + mensualités de prêt à venir (10 ans au plus)
        reste, m_ = b["disponible"], f"{jour_bilan:%Y-%m}"
        for i in range(120):
            besoin = deficit_total + mensualites.get(m_, 0) * (i == 0)   # fin du mois en cours
            m_ = mois_suivant(m_)
            besoin += mensualites.get(m_, 0)
            if besoin > 0 and reste - besoin <= 0:
                n = i + reste / besoin
                epuisement = {"mois": round(n, 1), "date": (jour_bilan + dt.timedelta(days=int(n * 30.44))).isoformat(),
                              "avec_prets": any(k <= m_ for k in mensualites)}
                break
            reste -= besoin

    # économies cumulées depuis le début du plan
    plan = P["debut_plan"]
    economies = []
    cumul = 0.0
    for s in serie:
        if s["mois"] < plan or s["mois"] > mois:
            continue
        cumul += ref - s["hors_scolarite"]
        economies.append({"mois": s["mois"], "economie": round(ref - s["hors_scolarite"], 2), "cumul": round(cumul, 2)})

    # catégories du mois
    a = agg.get(mois, {})
    lignes_cat = []
    for c in cats:
        if c["type"] != "Dépense" or c["nom"] in (CAT_INTERNE,):
            continue
        reel = a.get(("Dépense", c["nom"]), 0.0)
        moy3 = statistics.fmean([agg.get(p["mois"], {}).get(("Dépense", c["nom"]), 0.0) for p in precedents]) \
            if precedents else 0.0
        if reel == 0 and not c["budget"] and moy3 == 0:
            continue
        lignes_cat.append({"categorie": c["nom"], "depense": round(reel, 2), "budget": c["budget"],
                           "moyenne_3m": round(moy3, 2),
                           "ratio": (reel / c["budget"]) if c["budget"] else None,
                           "scolarite": c["nom"] == scol})
    lignes_cat.sort(key=lambda x: (x["scolarite"], -x["depense"]))
    revenus_cat = sorted(({"categorie": cat, "montant": round(v, 2)} for (t, cat), v in a.items()
                          if t == "Revenu" and abs(v) > 0.004), key=lambda x: -x["montant"])

    d0, d1 = f"{mois}-01", fin_de_mois(mois).isoformat()
    top = [dict(r) for r in con.execute(
        "SELECT id,date,compte,libelle,categorie,montant,statut FROM operations WHERE type='Dépense' "
        "AND date BETWEEN ? AND ? AND categorie!=? ORDER BY montant DESC LIMIT 10", (d0, d1, scol))]
    marchands = collections.defaultdict(lambda: [0.0, 0, ""])
    for r in con.execute("SELECT libelle, montant, categorie FROM operations WHERE type='Dépense' "
                         "AND statut!='provisoire' AND date BETWEEN ? AND ? AND categorie!=?", (d0, d1, scol)):
        k = cle_marchand(r["libelle"])
        marchands[k][0] += r["montant"]
        marchands[k][1] += 1
        marchands[k][2] = r["categorie"]
    top_marchands = sorted(({"marchand": k, "total": round(v[0], 2), "nb": v[1], "categorie": v[2]}
                            for k, v in marchands.items()), key=lambda x: -x["total"])[:8]

    # alertes
    alertes = []
    nb_a_classer = con.execute("SELECT COUNT(*) FROM operations WHERE statut='a_classer'").fetchone()[0]
    if nb_a_classer:
        alertes.append({"niveau": "warning", "texte": f"{nb_a_classer} opération(s) à classer"})
    nr = mobile.non_retrouvees(con)
    if nr:
        alertes.append({"niveau": "warning", "texte": f"{len(nr)} saisie(s) du téléphone absente(s) du relevé "
                        f"(la plus ancienne : {nr[0]['libelle']}, {nr[0]['montant']:.2f} € le "
                        f"{dt.date.fromisoformat(nr[0]['date']):%d/%m}) : à vérifier ou supprimer (onglet Opérations)"})
    cc = b["comptes"]["Compte courant"]
    if cc is not None and cc < float(P["coussin_courant"]):
        alertes.append({"niveau": "critical" if cc < 0 else "serious",
                        "texte": f"Compte courant à {cc:.0f} € (coussin visé : {float(P['coussin_courant']):.0f} €)"})
    depasses = [c for c in lignes_cat if c["ratio"] and c["ratio"] > 1 and not c["scolarite"]
                and c["depense"] - (c["budget"] or 0) >= 10]
    for c in depasses[:3]:
        alertes.append({"niveau": "serious",
                        "texte": f"{c['categorie']} : {c['depense']:.0f} € pour {c['budget']:.0f} € prévus"})
    if len(depasses) > 3:
        alertes.append({"niveau": "serious",
                        "texte": f"+ {len(depasses) - 3} autre(s) catégorie(s) au-dessus du budget"})
    resume_prets = None
    if avec_prets:
        lp = prets.liste(con, jour_bilan)
        resume_prets = {"dette": lp["dette_totale"], "prets": [
            {k: p[k] for k in ("id", "nom", "phase", "dette", "mensualite", "premiere_mensualite", "derniere_mensualite",
                               "mensualites_restantes", "prochaine")} for p in lp["prets"]]}
        for p in lp["prets"]:
            pm_ = p["premiere_mensualite"]
            if p["phase"] in ("différé", "à venir") and pm_ and pm_ <= mois_suivant(f"{jour_bilan:%Y-%m}", 12) + "-31":
                attente = (int(pm_[:4]) - jour_bilan.year) * 12 + int(pm_[5:7]) - jour_bilan.month
                alertes.append({"niveau": "serious" if attente <= 6 else "warning",
                                "texte": f"{p['nom']} : remboursement à partir du {dt.date.fromisoformat(pm_):%d/%m/%Y}, "
                                         f"{_eur(p['mensualite']).strip()}/mois pendant {p['mensualites_restantes']} mois"})
    nb_prov = con.execute("SELECT COUNT(*) FROM operations WHERE statut='provisoire' AND substr(date,1,7)=?",
                          (mois,)).fetchone()[0]

    projection = None
    if not mois_complet and nb_prov == 0:  # sans détail carte, l'extrapolation n'a pas de sens
        jours = calendar.monthrange(*map(int, mois.split("-")))[1]
        ecoule = derniere.day
        if ecoule >= 5:
            projection = {"hors_scolarite": round(courant["hors_scolarite"] / ecoule * jours, 2),
                          "jour": ecoule, "jours": jours}

    return {
        "mois": mois, "mois_disponibles": liste_mois, "derniere_operation": derniere.isoformat(),
        "mois_complet": mois_complet, "provisoire_dans_mois": nb_prov > 0,
        "params": P, "resume": courant, "serie": serie, "patrimoine": patrimoine, "bilan": b,
        "jour_bilan": jour_bilan.isoformat(),
        "rythme": {"mois_pris": [s["mois"] for s in complets], "depenses_hors_scol": round(moy_hors, 2),
                   "revenus": round(moy_rev, 2), "depenses": round(moy_dep, 2),
                   "deficit_train_de_vie": round(moy_hors - moy_rev, 2), "deficit_total": round(deficit_total, 2),
                   "variation_patrimoine": perte_mensuelle},
        "autonomie_mois": round(autonomie_mois, 1) if autonomie_mois else None,
        "epuisement": epuisement, "economies": economies, "categories": lignes_cat, "revenus": revenus_cat,
        "top_depenses": top, "top_marchands": top_marchands, "abonnements": abonnements(con, mois),
        "alertes": alertes, "projection": projection, "budget_hors_scolarite": round(budget_hors_scol, 2),
        "a_classer": nb_a_classer, "prets": resume_prets,
    }


def simulation(con) -> dict:
    """Données de départ du simulateur : moyennes par catégorie sur les derniers mois complets,
    revenus moyens, disponible actuel et échéancier de scolarité."""
    d = tableau_de_bord(con)
    P = d["params"]
    scol = P["categorie_scolarite"]
    mois_pris = d["rythme"]["mois_pris"]
    n = max(1, len(mois_pris))
    sommes = collections.defaultdict(lambda: collections.defaultdict(float))
    if mois_pris:
        for r in con.execute("SELECT substr(date,1,7) m, categorie, type, SUM(montant) s FROM operations "
                             "WHERE type IN ('Dépense','Revenu') AND substr(date,1,7) BETWEEN ? AND ? GROUP BY 1,2,3",
                             (mois_pris[0], mois_pris[-1])):
            sommes[(r["type"], r["categorie"])][r["m"]] += r["s"]
    cats = []
    for c in con.execute("SELECT * FROM categories WHERE type='Dépense' ORDER BY ordre, nom"):
        if c["nom"] == scol:
            continue
        par_mois = [sommes[("Dépense", c["nom"])].get(m, 0.0) for m in mois_pris]
        moy = sum(par_mois) / n
        if moy < 0.5 and not c["budget"]:
            continue
        cats.append({"categorie": c["nom"], "moyenne": round(moy, 2), "budget": c["budget"],
                     "min": round(min(par_mois, default=0), 2), "max": round(max(par_mois, default=0), 2),
                     "fixe": c["nom"] in ("Frais bancaires & agios",)})
    cats.sort(key=lambda x: -x["moyenne"])
    revenus = sorted(({"categorie": cat, "moyenne": round(sum(v.values()) / n, 2)}
                      for (t, cat), v in sommes.items() if t == "Revenu" and sum(v.values()) > 0),
                     key=lambda x: -x["moyenne"])
    jour = dt.date.fromisoformat(d["jour_bilan"])
    mois_courant = f"{jour:%Y-%m}"
    deja_scol = con.execute("SELECT COUNT(*) FROM operations WHERE categorie=? AND substr(date,1,7)=? AND montant>0",
                            (scol, mois_courant)).fetchone()[0] > 0
    jours_mois = calendar.monthrange(jour.year, jour.month)[1]
    return {
        "mois_pris": mois_pris, "jour": d["jour_bilan"], "disponible": d["bilan"]["disponible"],
        "coussin": float(P["coussin_courant"]), "categories": cats, "revenus": revenus,
        "revenus_total": round(sum(r["moyenne"] for r in revenus), 2),
        "train_de_vie": round(sum(c["moyenne"] for c in cats), 2),
        "scolarite": {"mensualite": float(P["scolarite_mensualite"]), "derniere": P["scolarite_derniere"],
                      "deja_payee_ce_mois": deja_scol},
        "date_cible": P["date_cible"], "mois_courant": mois_courant,
        "mensualites_pret": prets.mensualites_futures(con, jour),
        "reste_mois": round((jours_mois - jour.day) / jours_mois, 3),
        "budget_total": d["budget_hors_scolarite"],
    }


def abonnements(con, mois: str) -> dict:
    """Dépenses récurrentes : même commerçant, ≥ 3 mois différents sur les 6 derniers, montants proches."""
    debut = mois_suivant(mois, -5) + "-01"
    fin = fin_de_mois(mois).isoformat()
    par = collections.defaultdict(lambda: collections.defaultdict(float))
    cat = {}
    for r in con.execute("SELECT date, libelle, montant, categorie FROM operations WHERE type='Dépense' "
                         "AND statut='ok' AND date BETWEEN ? AND ? AND categorie NOT IN (?,?)",
                         (debut, fin, CAT_CARTE_NON_DETAILLE, params(con)["categorie_scolarite"])):
        k = cle_marchand(r["libelle"])
        par[k][r["date"][:7]] += r["montant"]
        cat[k] = r["categorie"]
    liste = []
    for k, mm in par.items():
        vals = [v for v in mm.values() if v > 0]
        if len(vals) < 3:
            continue
        med = statistics.median(vals)
        if med <= 0 or max(vals) > med * 1.6 + 2 or min(vals) < med * 0.5:
            continue
        if cat[k] in ("Courses alimentaires", "Distributeurs & petites conso", "Restaurants & fast-food",
                      "Bars, sorties & soirées", "Transport & déplacements"):
            continue
        liste.append({"marchand": k, "categorie": cat[k], "mensuel": round(med, 2), "mois": len(vals),
                      "dernier": max(mm)})
    liste.sort(key=lambda x: -x["mensuel"])
    return {"liste": liste, "total": round(sum(x["mensuel"] for x in liste), 2)}


# --------------------------------------------------------------------------- CLI

def _eur(v):
    return f"{v:>10,.2f} €".replace(",", " ").replace(".", ",")


def cli(argv: list[str]) -> int:
    for flux_sortie in (sys.stdout, sys.stderr):
        try:
            flux_sortie.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    if not argv or argv[0] in ("aide", "-h", "--help"):
        print(__doc__)
        print("""Commandes :
  serve [--port 8790]            lance le tableau de bord (http://127.0.0.1:8790)
  import FICHIER.xlsx [--simuler] importe un export « toutes mes opérations » du CIC
  a-classer                      liste les opérations à classer (id, suggestion)
  classer ID[,ID…] "Catégorie" [--regle auto|REGEX] [--sans-similaires]
  valider-suggestions ID[,ID…]   accepte la catégorie suggérée
  categories                     liste les catégories et budgets
  budget "Catégorie" MONTANT     change le budget mensuel d'une catégorie
  categorie-ajouter "Nom" Dépense|Revenu [BUDGET]
  solde COMPTE MONTANT [AAAA-MM-JJ]   saisit un solde (Compte courant, Livret A, LDD, Espèces / autre, Encours carte…)
  param CLE VALEUR               change un paramètre (voir `param`)
  resume [AAAA-MM]               indicateurs du mois dans le terminal
  regles                         liste les règles manuelles
    rapport [AAAA-MM] [--notifier] (re)génère le rapport du mois (défaut : 2 derniers mois complets)
  demander ID[,ID…] "question"   signale un commerçant non identifié dans l'onglet À classer
  correspondances                régénère correspondances.md (mémoire de classement, à côté de la base)
  habitudes                      commerçants récurrents (abonnements, habitudes)
  prets                          prêts en cours : dette, prochaine échéance, mensualités restantes
  pret-import FICHIER.csv "Nom" [--preteur X] [--motif REGEX] [--taux 1.2]
                                 ajoute un prêt depuis son échéancier CSV (`pret-modele` pour le format)
  pret-calcul "Nom" MONTANT TAUX AAAA-MM-JJ DUREE [--differe N] [--partiel] [--motif REGEX]
                                 ajoute un prêt à mensualités constantes (échéancier calculé)
  pret-motif ID REGEX            libellé bancaire des mensualités (classées « Remboursement de prêt »)
  pret-supprimer ID              retire un prêt et son échéancier
  sauvegarde                     copie la base dans sauvegardes/""")
        return 0
    cmd, args = argv[0], argv[1:]
    con = connect()
    if cmd == "serve":
        import server
        port = int(args[args.index("--port") + 1]) if "--port" in args else 8790
        server.serve(port)
    elif cmd == "import":
        r = importer(con, Path(args[0]), simuler="--simuler" in args)
        print(json.dumps(r, ensure_ascii=False, indent=1))
    elif cmd == "a-classer":
        rows = con.execute("SELECT * FROM operations WHERE statut='a_classer' ORDER BY date").fetchall()
        for o in rows:
            sens = "+" if o["type"] == "Revenu" else "-"
            print(f"{o['id']:>5}  {o['date']}  {o['compte'][:6]:<6} {sens}{o['montant']:>9.2f}  "
                  f"{o['libelle'][:70]:<70}  → {o['suggestion'] or '?'}" + (f"  [question : {o['question']}]" if o['question'] else ""))
        print(f"{len(rows)} opération(s) à classer")
    elif cmd == "classer":
        ids = [int(x) for x in args[0].split(",")]
        regle = args[args.index("--regle") + 1] if "--regle" in args else None
        print(reclasser(con, ids, args[1], regle, similaires="--sans-similaires" not in args))
        import suivi
        suivi.rafraichir_rapports(con)
    elif cmd in ("prets", "pret-import", "pret-calcul", "pret-motif", "pret-supprimer", "pret-modele"):
        opt = lambda k, d=None: args[args.index(k) + 1] if k in args else d  # noqa: E731
        if cmd == "pret-modele":
            print(prets.MODELE_CSV, end="")
            return 0
        if cmd == "pret-import":
            sauvegarder(con, "pret")
            lignes = prets.lire_csv(Path(args[0]).read_text(encoding="utf-8-sig"))
            taux = opt("--taux")
            pid = prets.ajouter(con, args[1], lignes, opt("--preteur", ""), opt("--motif", ""),
                                float(taux) if taux else None, "csv")
            print(f"Prêt {pid} ajouté : {len(lignes)} lignes d'échéancier")
        elif cmd == "pret-calcul":
            sauvegarder(con, "pret")
            par = {"montant": float(args[1]), "taux": float(args[2]), "deblocage": args[3], "duree": int(args[4]),
                   "differe": int(opt("--differe", 0)), "type_differe": "partiel" if "--partiel" in args else "total"}
            lignes = prets.calculer(**par)
            pid = prets.ajouter(con, args[0], lignes, opt("--preteur", ""), opt("--motif", ""), par["taux"], "calcul", par)
            print(f"Prêt {pid} ajouté : {len(lignes)} lignes d'échéancier")
        elif cmd == "pret-motif":
            prets.modifier(con, int(args[0]), motif=args[1])
            print(f"Mensualités reconnues par « {args[1]} » ; {appliquer_classement(con)} opération(s) reclassée(s)")
        elif cmd == "pret-supprimer":
            sauvegarder(con, "pret")
            prets.supprimer(con, int(args[0]))
            print("Prêt supprimé")
        if cmd != "prets":
            import suivi
            suivi.rafraichir_rapports(con)
        lp = prets.liste(con)
        for p in lp["prets"]:
            pr = p["prochaine"]
            print(f"[{p['id']}] {p['nom']} ({p['preteur'] or '—'}) — {p['phase']}\n"
                  f"    dette au {lp['jour']} :{_eur(p['dette'])}   emprunté :{_eur(p['emprunte'])}   "
                  f"intérêts totaux :{_eur(p['interets_total'])}")
            if p["premiere_mensualite"]:
                print(f"    mensualités :{_eur(p['mensualite'] or 0)} du {p['premiere_mensualite']} au "
                      f"{p['derniere_mensualite']} ({p['mensualites_restantes']} restantes, reste à payer{_eur(p['reste_a_payer'])})")
            if pr:
                print(f"    prochaine : {pr['date']}{_eur(pr['montant'])}")
            print(f"    motif bancaire : {p['motif'] or '(aucun)'}")
        print(f"Dette totale :{_eur(lp['dette_totale'])}" if lp["prets"] else "Aucun prêt enregistré.")
    elif cmd == "valider-suggestions":
        n = 0
        for i in (int(x) for x in args[0].split(",")):
            o = con.execute("SELECT suggestion FROM operations WHERE id=?", (i,)).fetchone()
            if o and o["suggestion"]:
                reclasser(con, [i], o["suggestion"], similaires=False)
                n += 1
        print(f"{n} suggestion(s) validée(s) ; {appliquer_classement(con)} autre(s) classée(s) par ricochet")
        import suivi
        suivi.rafraichir_rapports(con)
    elif cmd == "categories":
        for c in con.execute("SELECT * FROM categories ORDER BY type, ordre"):
            b = f"{c['budget']:.0f} €" if c["budget"] is not None else ""
            print(f"{c['type']:<10} {c['nom']:<45} {b}")
    elif cmd == "budget":
        n = con.execute("UPDATE categories SET budget=? WHERE nom=?", (float(args[1]), args[0])).rowcount
        con.commit()
        print("ok" if n else "catégorie inconnue")
    elif cmd == "categorie-ajouter":
        con.execute("INSERT INTO categories VALUES(?,?,?,500,NULL)",
                    (args[0], args[1], float(args[2]) if len(args) > 2 else None))
        con.commit()
        print("ok")
    elif cmd == "solde":
        jour = args[2] if len(args) > 2 else dt.date.today().isoformat()
        con.execute("INSERT OR REPLACE INTO soldes VALUES(?,?,?,'manuel')", (jour, args[0], float(args[1])))
        con.commit()
        print("ok")
    elif cmd == "param":
        if len(args) < 2:
            for k, v in params(con).items():
                print(f"{k:<28} {v}")
        else:
            con.execute("UPDATE params SET valeur=? WHERE cle=?", (args[1], args[0]))
            con.commit()
            print("ok")
    elif cmd == "regles":
        for r in con.execute("SELECT * FROM regles WHERE origine='manuel' ORDER BY id"):
            print(f"{r['id']:>4}  {r['compte'] or '*':<15} {r['motif']:<45} → {r['categorie']}")
    elif cmd == "resume":
        d = tableau_de_bord(con, args[0] if args else None)
        r = d["resume"]
        print(f"== {d['mois']} {'(en cours)' if not d['mois_complet'] else ''} — dernière opération {d['derniere_operation']}")
        print(f"Revenus             {_eur(r['revenus'])}")
        print(f"Dépenses            {_eur(r['depenses'])}   dont scolarité {_eur(r['scolarite'])}")
        print(f"Hors scolarité      {_eur(r['hors_scolarite'])}   budget {_eur(d['budget_hors_scolarite'])}")
        print(f"Solde du mois       {_eur(r['solde'])}")
        print(f"Disponible          {_eur(d['bilan']['disponible'])}   patrimoine net {_eur(d['bilan']['patrimoine_net'])}")
        if d["epuisement"]:
            print(f"Au rythme actuel ({d['rythme']['deficit_total']:.0f} €/mois de déficit), disponible épuisé vers "
                  f"{d['epuisement']['date']}")
        for a in d["alertes"]:
            print(f"[{a['niveau']}] {a['texte']}")
        print("Catégories :")
        for c in d["categories"]:
            b = f"/ {c['budget']:.0f}" if c["budget"] else ""
            print(f"  {c['categorie'][:40]:<40} {c['depense']:>8.2f} {b}")
    elif cmd == "rapport":
        import suivi
        if args and args[0] != "--notifier":
            d = suivi.generer_rapport(con, args[0])
        else:
            suivi.rafraichir_rapports(con)
            d = suivi.rapport(con, suivi.dernier_mois_complet(con))
        if "--notifier" in args and d:
            suivi.notifier(d)
        print(json.dumps({k: d[k] for k in ("mois", "definitif", "budget", "conseils", "points_forts")}, ensure_ascii=False, indent=1))
    elif cmd == "demander":
        ids = [int(x) for x in args[0].split(",")]
        q = " ".join(args[1:]) or "Je n'arrive pas à identifier ce commerçant : de quoi s'agit-il ?"
        con.executemany("UPDATE operations SET question=?, statut=CASE WHEN statut='ok' THEN 'a_classer' ELSE statut END "
                        "WHERE id=?", [(q, i) for i in ids])
        con.commit()
        print(f"{len(ids)} opération(s) signalée(s) dans l'onglet À classer")
    elif cmd == "correspondances":
        import suivi
        print(suivi.exporter_correspondances(con))
    elif cmd == "habitudes":
        import suivi
        for y in suivi.habitudes(con)["liste"]:
            print(f"{y['mensuel']:>8.2f} €/mois  {y['passages_mois']:>4} pass./mois  {y['type']:<11} {y['marchand'][:40]:<40} {y['categorie']}")
    elif cmd == "sauvegarde":
        print(sauvegarder(con, "manuelle"))
    else:
        print(f"Commande inconnue : {cmd}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(cli(sys.argv[1:]))
