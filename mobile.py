"""Saisie des dépenses depuis le téléphone (appli /m/, via Tailscale).

- Une saisie devient une opération `source='mobile'` :
    carte / virement → statut 'manuel' (en attente du relevé), compte Carte / Compte courant ;
    espèces          → statut 'ok' (n'apparaîtra jamais dans le relevé), compte « Espèces / autre ».
- À l'import du relevé, chaque saisie 'manuel' retrouvée (même montant, date proche) est supprimée :
  la ligne de la banque la remplace et reprend sa catégorie si elle n'était pas classée.
- Les saisies carte déjà couvertes par l'encours carte (achats pas encore détaillés) sont déduites
  de la ligne provisoire, pour ne pas compter deux fois.
- Un remboursement reçu (sens « rembours ») devient une opération de type Revenu, dans une catégorie
  de revenu (ex. « Remboursements (santé, achats, ventes) ») ; il est rapproché à l'import comme une dépense.
- Le téléphone s'authentifie avec un jeton obtenu par un code d'association à usage unique.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import secrets
import threading
import time

MOYENS = {   # moyen de paiement → (compte, statut)
    "carte": ("Carte", "manuel"),
    "virement": ("Compte courant", "manuel"),
    "especes": ("Espèces / autre", "ok"),
}
FENETRE = (-2, 6)          # jours : date banque − date saisie acceptée
FENETRE_AUTRE_COMPTE = (-1, 3)
MARGE_NON_RETROUVEE = 3    # jours de tolérance avant de déclarer une saisie absente du relevé

SCHEMA = """
CREATE TABLE IF NOT EXISTS appareils(
  id INTEGER PRIMARY KEY, nom TEXT, jeton_hash TEXT NOT NULL UNIQUE, cree TEXT, vu TEXT);
"""


def preparer(con):
    con.executescript(SCHEMA)


def _hash(jeton: str) -> str:
    return hashlib.sha256(jeton.encode()).hexdigest()


# --------------------------------------------------------------------------- association du téléphone

_verrou = threading.Lock()
_code: dict = {}   # {"code", "expire", "essais"} — en mémoire du serveur, un seul code actif


def nouveau_code(duree_s: int = 600) -> dict:
    with _verrou:
        _code.clear()
        _code.update(code=f"{secrets.randbelow(10**6):06d}", expire=time.time() + duree_s, essais=0)
        return {"code": _code["code"], "expire_dans": duree_s}


def associer(con, code: str, nom: str = "") -> str:
    with _verrou:
        if not _code or time.time() > _code["expire"]:
            raise PermissionError("code expiré : génère-en un nouveau sur le PC")
        _code["essais"] += 1
        if _code["essais"] > 5:
            _code.clear()
            raise PermissionError("trop d'essais : génère un nouveau code sur le PC")
        if not secrets.compare_digest(str(code).strip(), _code["code"]):
            raise PermissionError("code incorrect")
        _code.clear()
    jeton = secrets.token_urlsafe(32)
    with con:
        con.execute("INSERT INTO appareils(nom, jeton_hash, cree) VALUES(?,?,?)",
                    ((nom or "Téléphone")[:60], _hash(jeton), dt.datetime.now().isoformat(timespec="seconds")))
    return jeton


def authentifier(con, jeton: str | None) -> bool:
    if not jeton:
        return False
    r = con.execute("SELECT id FROM appareils WHERE jeton_hash=?", (_hash(jeton),)).fetchone()
    if r:
        con.execute("UPDATE appareils SET vu=? WHERE id=?", (dt.datetime.now().isoformat(timespec="seconds"), r["id"]))
        con.commit()
    return bool(r)


def appareils(con) -> list[dict]:
    return [dict(r) for r in con.execute("SELECT id, nom, cree, vu FROM appareils ORDER BY id")]


def oublier_appareil(con, aid: int):
    with con:
        con.execute("DELETE FROM appareils WHERE id=?", (aid,))


# --------------------------------------------------------------------------- saisies

def _date(s) -> dt.date:
    return dt.date.fromisoformat(str(s)[:10])


def ajouter(con, d: dict) -> dict:
    """d = {uid, date, montant, categorie, moyen, sens?, libelle?}. Idempotent sur uid (renvois de la file).

    sens : « depense » (défaut) ou « rembours » (argent reçu, opération de type Revenu)."""
    import fin
    uid = str(d.get("uid") or "").strip()
    if not 8 <= len(uid) <= 64:
        raise ValueError("identifiant de saisie invalide")
    cle = f"mobile|{uid}"
    deja = con.execute("SELECT id FROM operations WHERE cle=?", (cle,)).fetchone()
    if deja:
        return {"ok": True, "id": deja["id"], "deja_recue": True}
    montant = round(float(str(d["montant"]).replace(",", ".")), 2)
    if not 0 < montant < 100000:
        raise ValueError("montant invalide")
    jour = _date(d.get("date") or dt.date.today())
    if jour > dt.date.today() + dt.timedelta(days=1):
        raise ValueError("date dans le futur")
    moyen = d.get("moyen", "carte")
    if moyen not in MOYENS:
        raise ValueError("moyen de paiement inconnu")
    sens = d.get("sens") or "depense"
    if sens not in ("depense", "rembours"):
        raise ValueError("sens inconnu")
    type_ = "Revenu" if sens == "rembours" else "Dépense"
    cat = d["categorie"]
    if fin.types_categories(con).get(cat) != type_:
        raise ValueError(f"catégorie {'de revenu' if type_ == 'Revenu' else 'de dépense'} inconnue : {cat}")
    compte, statut = MOYENS[moyen]
    libelle = fin.norm_libelle(d.get("libelle") or "")[:120] or cat
    # déjà dans un relevé importé ? (saisie faite après coup)
    if statut == "manuel":
        trouve = _chercher_banque(con, compte, jour, fin.flux(type_, montant))
        if trouve:
            return {"ok": True, "deja_dans_releve": dict(trouve)}
    with con:
        cur = con.execute(
            "INSERT INTO operations(date,compte,libelle,montant,type,categorie,statut,source,cle) "
            "VALUES(?,?,?,?,?,?,?,'mobile',?)",
            (jour.isoformat(), compte, libelle, montant, type_, cat, statut, cle))
    return {"ok": True, "id": cur.lastrowid}


def _chercher_banque(con, compte: str, jour: dt.date, flux_: float):
    """Ligne d'un relevé importé de même sens réel (flux) et même montant, à date proche."""
    a, b = FENETRE
    return con.execute(
        "SELECT id, date, libelle, categorie FROM operations WHERE compte=? AND type!='Interne' "
        "AND source LIKE 'import:%' "
        "AND abs((CASE WHEN type IN ('Revenu','Prêt reçu') THEN montant ELSE -montant END)-?)<0.005 "
        "AND date BETWEEN ? AND ? ORDER BY abs(julianday(date)-julianday(?)) LIMIT 1",
        (compte, flux_, (jour + dt.timedelta(days=a)).isoformat(), (jour + dt.timedelta(days=b)).isoformat(),
         jour.isoformat())).fetchone()


def supprimer(con, uid: str) -> dict:
    with con:
        n = con.execute("DELETE FROM operations WHERE cle=? AND source='mobile'", (f"mobile|{uid}",)).rowcount
    return {"ok": True, "supprimees": n}


def supprimer_id(con, oid: int) -> dict:
    with con:
        n = con.execute("DELETE FROM operations WHERE id=? AND source='mobile'", (oid,)).rowcount
    return {"ok": True, "supprimees": n}


def limites_releve(con) -> dict:
    """Date jusqu'à laquelle chaque compte est connu en détail par les relevés importés."""
    out = {}
    for compte in ("Carte", "Compte courant"):
        r = con.execute("SELECT MAX(date) FROM operations WHERE compte=? AND statut!='provisoire' "
                        "AND source LIKE 'import:%'", (compte,)).fetchone()[0]
        out[compte] = r
    tel = con.execute("SELECT MAX(date) FROM soldes WHERE source LIKE 'import:%'").fetchone()[0]
    if tel:   # compte courant : détaillé jusqu'au jour de l'export
        out["Compte courant"] = max(out["Compte courant"] or tel, tel)
    return out


def non_retrouvees(con) -> list[dict]:
    """Saisies carte/virement plus anciennes que le détail des relevés et pourtant absentes."""
    lim = limites_releve(con)
    out = []
    for r in con.execute("SELECT * FROM operations WHERE source='mobile' AND statut='manuel' ORDER BY date"):
        l = lim.get(r["compte"])
        if l and _date(r["date"]) < _date(l) - dt.timedelta(days=MARGE_NON_RETROUVEE):
            out.append(dict(r))
    return out


def lister(con, n: int = 40) -> dict:
    nr = {r["id"] for r in non_retrouvees(con)}
    ops = []
    for r in con.execute("SELECT id, date, compte, libelle, montant, type, categorie, statut, cle FROM operations "
                         "WHERE source='mobile' ORDER BY date DESC, id DESC LIMIT ?", (n,)):
        o = dict(r)
        o["uid"] = o.pop("cle").split("|", 1)[1]
        o["etat"] = "non_retrouvee" if o["id"] in nr else ("definitive" if o["statut"] == "ok" else "en_attente")
        ops.append(o)
    return {"saisies": ops, "en_attente": con.execute(
        "SELECT COUNT(*) FROM operations WHERE source='mobile' AND statut='manuel'").fetchone()[0],
            "non_retrouvees": len(nr)}


# --------------------------------------------------------------------------- import du relevé

def rapprocher(con, ajout: list[tuple], flux: list[float]) -> dict:
    """Associe les nouvelles lignes du relevé aux saisies 'manuel'.

    `ajout` : tuples de fin.importer (date, compte, libelle, montant, type, categorie, statut, suggestion,
    periode_carte, source, cle), modifiés sur place quand la ligne reprend la catégorie de la saisie.
    Renvoie {"supprimer": [ids], "notes": {cle: note}, "detail": [...]}.
    """
    import fin
    manuelles = [dict(r) for r in con.execute(
        "SELECT * FROM operations WHERE source='mobile' AND statut='manuel'")]
    if not manuelles:
        return {"supprimer": [], "notes": {}, "detail": []}
    types = fin.types_categories(con)
    candidats = []   # (priorité, écart, i_ajout, i_manuelle)
    for i, (t, f) in enumerate(zip(ajout, flux)):
        if t[4] == "Interne":   # ex. prélèvement mensuel de la carte : jamais une saisie
            continue
        jb = _date(t[0])
        for j, m in enumerate(manuelles):
            if abs(f - fin.flux(m["type"], m["montant"])) > 0.005:   # même sens et même montant
                continue
            ecart = (jb - _date(m["date"])).days
            meme = t[1] == m["compte"]
            a, b = FENETRE if meme else FENETRE_AUTRE_COMPTE
            if a <= ecart <= b:
                candidats.append((0 if meme else 1, abs(ecart), i, j))
    candidats.sort()
    pris_a, pris_m = set(), set()
    res = {"supprimer": [], "notes": {}, "detail": []}
    for _, _, i, j in candidats:
        if i in pris_a or j in pris_m:
            continue
        pris_a.add(i)
        pris_m.add(j)
        m, t = manuelles[j], ajout[i]
        res["supprimer"].append(m["id"])
        reprend = t[6] == "a_classer" and types.get(m["categorie"]) == m["type"]
        if reprend:
            ajout[i] = (t[0], t[1], t[2], t[3], m["type"], m["categorie"], "ok", None, t[8], t[9], t[10])
        if m["libelle"] and m["libelle"] != m["categorie"]:
            res["notes"][t[10]] = f"Saisie mobile : {m['libelle']}"
        res["detail"].append({"saisie": m["date"], "releve": t[0], "montant": m["montant"], "libelle": t[2],
                              "categorie": ajout[i][5], "categorie_reprise": reprend})
    res["restantes"] = [m for j, m in enumerate(manuelles) if j not in pris_m]
    return res


def carte_dans_fenetre(restantes: list[dict], debut: dt.date, fin_: dt.date) -> float:
    """Total des saisies carte non retrouvées couvertes par l'encours [debut, fin_]."""
    return round(sum(m["montant"] for m in restantes
                     if m["compte"] == "Carte" and m["type"] == "Dépense" and debut <= _date(m["date"]) <= fin_), 2)
