"""Serveur local du tableau de bord (stdlib uniquement). Écoute sur 127.0.0.1."""
from __future__ import annotations

import datetime as dt
import json
import re
import tempfile
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import fin
import prets
import suivi

STATIC = Path(__file__).parent / "static"
TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
         ".css": "text/css; charset=utf-8", ".svg": "image/svg+xml", ".png": "image/png"}
MAX_UPLOAD = 20 * 1024 * 1024


class Handler(BaseHTTPRequestHandler):
    server_version = "finances/1.0"

    def log_message(self, fmt, *args):  # journal discret
        if not self.path.startswith("/static"):
            super().log_message(fmt, *args)

    # -- sécurité : uniquement localhost, et en-tête dédié pour les écritures (anti-CSRF / DNS rebinding)
    def _hote_ok(self) -> bool:
        hote = (self.headers.get("Host") or "").split(":")[0]
        return hote in ("127.0.0.1", "localhost")

    def _json(self, data, code=200):
        body = json.dumps(data, ensure_ascii=False, default=str).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _erreur(self, code, msg):
        self._json({"erreur": msg}, code)

    def do_GET(self):
        if not self._hote_ok():
            return self._erreur(403, "hôte refusé")
        u = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        try:
            if u.path in ("/", "/index.html"):
                return self._fichier(STATIC / "index.html")
            if u.path.startswith("/static/"):
                f = (STATIC / u.path[len("/static/"):]).resolve()
                if STATIC.resolve() not in f.parents or not f.is_file():
                    return self._erreur(404, "introuvable")
                return self._fichier(f)
            con = fin.connect()
            try:
                if u.path == "/api/dashboard":
                    return self._json(fin.tableau_de_bord(con, q.get("mois") or None))
                if u.path == "/api/meta":
                    return self._json(meta(con))
                if u.path == "/api/jauges":
                    return self._json(suivi.suivi_budgets(con, q.get("mois") or None))
                if u.path == "/api/defis":
                    return self._json(suivi.defis(con))
                if u.path == "/api/habitudes":
                    return self._json(suivi.habitudes(con))
                if u.path == "/api/rapports":
                    return self._json({"rapports": suivi.liste_rapports(con)})
                if u.path == "/api/rapport":
                    r = suivi.rapport(con, q.get("mois", ""))
                    return self._json(r) if r else self._erreur(404, "pas de rapport pour ce mois")
                if u.path == "/api/simulation":
                    return self._json(fin.simulation(con))
                if u.path == "/api/prets":
                    return self._json(prets.liste(con))
                if u.path == "/api/pret-modele":
                    return self._json({"csv": prets.MODELE_CSV})
                if u.path == "/api/operations":
                    return self._json(operations(con, q))
            finally:
                con.close()
            self._erreur(404, "introuvable")
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            self._erreur(500, str(e))

    def do_POST(self):
        if not self._hote_ok() or self.headers.get("X-Finances") != "1":
            return self._erreur(403, "requête refusée")
        u = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        n = int(self.headers.get("Content-Length") or 0)
        if n > MAX_UPLOAD:
            return self._erreur(413, "fichier trop gros")
        corps = self.rfile.read(n)
        con = fin.connect()
        try:
            if u.path == "/api/import":
                nom = re.sub(r"[^\w.\- ]", "_", self.headers.get("X-Filename") or "export.xlsx")
                with tempfile.TemporaryDirectory() as td:
                    p = Path(td) / nom
                    p.write_bytes(corps)
                    return self._json(fin.importer(con, p, simuler=q.get("simuler") == "1"))
            d = json.loads(corps or b"{}")
            if u.path == "/api/classer":
                ids = [int(i) for i in d["ids"]]
                libs = [r[0] for r in con.execute(f"SELECT libelle FROM operations WHERE id IN ({','.join('?' * len(ids))})", ids)]
                res = fin.reclasser(con, ids, d["categorie"], d.get("regle") or None, similaires=True)
                con.execute(f"UPDATE operations SET question=NULL WHERE id IN ({','.join('?' * len(ids))})", ids)
                if d.get("precision"):
                    con.execute(f"UPDATE operations SET note=? WHERE id IN ({','.join('?' * len(ids))})", [d["precision"], *ids])
                con.commit()
                if d.get("regle") and libs:   # choix mémorisé → noté dans les correspondances du skill
                    suivi.ajouter_indication(libs[0], d["categorie"], d.get("precision") or "")
                suivi.rafraichir_rapports(con)
                return self._json(res)
            if u.path == "/api/valider":
                ok = 0
                for i in d["ids"]:
                    o = con.execute("SELECT suggestion FROM operations WHERE id=?", (int(i),)).fetchone()
                    if o and o["suggestion"]:
                        fin.reclasser(con, [int(i)], o["suggestion"], similaires=False)
                        ok += 1
                res = {"validees": ok, "reclassees_auto": fin.appliquer_classement(con)}
                suivi.rafraichir_rapports(con)
                return self._json(res)
            if u.path == "/api/budget":
                b = d.get("budget")
                con.execute("UPDATE categories SET budget=? WHERE nom=?",
                            (None if b in (None, "") else float(b), d["categorie"]))
                con.commit()
                return self._json({"ok": True})
            if u.path == "/api/budgets":
                with con:
                    for cat, v in d["budgets"].items():
                        con.execute("UPDATE categories SET budget=? WHERE nom=? AND type='Dépense'",
                                    (round(float(v), 2), cat))
                return self._json({"ok": True, "n": len(d["budgets"])})
            if u.path == "/api/defi":
                if d.get("arreter"):
                    return self._json(suivi.arreter_defi(con, int(d["arreter"])))
                return self._json(suivi.ajouter_defi(con, d.get("portee"), d.get("cible"), d.get("mesure", "montant"),
                                                     d.get("seuil")))
            if u.path == "/api/coupe":
                return self._json(suivi.couper(con, d["marchand"], retirer=bool(d.get("retirer"))))
            if u.path == "/api/rapport":
                if d.get("mois"):
                    return self._json(suivi.generer_rapport(con, d["mois"]))
                return self._json({"mois": suivi.rafraichir_rapports(con)})
            if u.path == "/api/categorie":
                if d.get("type") not in ("Dépense", "Revenu"):
                    return self._erreur(400, "type invalide")
                con.execute("INSERT INTO categories VALUES(?,?,?,500,?)",
                            (d["nom"].strip(), d["type"], float(d["budget"]) if d.get("budget") else None,
                             d.get("commentaire")))
                con.commit()
                return self._json({"ok": True})
            if u.path == "/api/solde":
                jour = d.get("date") or dt.date.today().isoformat()
                dt.date.fromisoformat(jour)
                con.execute("INSERT OR REPLACE INTO soldes VALUES(?,?,?,'manuel')",
                            (jour, d["compte"], float(d["solde"])))
                con.commit()
                return self._json({"ok": True})
            if u.path == "/api/param":
                if d["cle"] not in fin.PARAMS_DEFAUT:
                    return self._erreur(400, "paramètre inconnu")
                con.execute("UPDATE params SET valeur=? WHERE cle=?", (str(d["valeur"]), d["cle"]))
                con.commit()
                return self._json({"ok": True})
            if u.path == "/api/pret":
                if d.get("supprimer"):
                    fin.sauvegarder(con, "pret")
                    prets.supprimer(con, int(d["supprimer"]))
                elif d.get("id"):
                    prets.modifier(con, int(d["id"]), d.get("nom"), d.get("preteur"), d.get("motif"))
                else:
                    fin.sauvegarder(con, "pret")
                    if d.get("csv"):
                        lignes, source, par = prets.lire_csv(d["csv"]), "csv", None
                    else:
                        par = {"montant": float(d["montant"]), "taux": float(d["taux"]), "deblocage": d["deblocage"],
                               "duree": int(d["duree"]), "differe": int(d.get("differe") or 0),
                               "type_differe": d.get("type_differe") or "total"}
                        lignes, source = prets.calculer(**par), "calcul"
                    taux = d.get("taux")
                    prets.ajouter(con, d.get("nom", ""), lignes, d.get("preteur") or "", d.get("motif") or "",
                                  float(taux) if taux not in (None, "") else None, source, par)
                n = fin.appliquer_classement(con)
                suivi.rafraichir_rapports(con)
                return self._json({"ok": True, "reclassees": n, **prets.liste(con)})
            if u.path == "/api/note":
                con.execute("UPDATE operations SET note=? WHERE id=?", (d.get("note") or None, int(d["id"])))
                con.commit()
                return self._json({"ok": True})
            self._erreur(404, "introuvable")
        except (ValueError, KeyError) as e:
            self._erreur(400, str(e))
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            self._erreur(500, str(e))
        finally:
            con.close()

    def _fichier(self, f: Path):
        body = f.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", TYPES.get(f.suffix, "application/octet-stream"))
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def meta(con) -> dict:
    return {
        "categories": [dict(r) for r in con.execute("SELECT * FROM categories ORDER BY type DESC, ordre, nom")],
        "params": fin.params(con),
        "comptes": fin.comptes_actifs(con) + ["Encours carte"],
        "imports": [dict(r) for r in con.execute("SELECT * FROM imports ORDER BY id DESC LIMIT 12")],
        "soldes_recents": [dict(r) for r in con.execute(
            "SELECT * FROM soldes WHERE date=(SELECT MAX(date) FROM soldes s2 WHERE s2.compte=soldes.compte)")],
        "regles_manuelles": con.execute("SELECT COUNT(*) FROM regles WHERE origine='manuel'").fetchone()[0],
        "a_classer": con.execute("SELECT COUNT(*) FROM operations WHERE statut='a_classer'").fetchone()[0],
    }


def operations(con, q: dict) -> dict:
    sql = "SELECT * FROM operations WHERE 1=1"
    args: list = []
    if q.get("mois"):
        sql += " AND substr(date,1,7)=?"
        args.append(q["mois"])
    if q.get("statut"):
        sql += " AND statut=?"
        args.append(q["statut"])
    if q.get("categorie"):
        sql += " AND categorie=?"
        args.append(q["categorie"])
    if q.get("compte"):
        sql += " AND compte=?"
        args.append(q["compte"])
    if q.get("internes") != "1":
        sql += " AND type!='Interne'"
    if q.get("q"):
        sql += " AND (libelle LIKE ? OR note LIKE ?)"
        args += [f"%{q['q']}%"] * 2
    sql += " ORDER BY date DESC, id DESC LIMIT 3000"
    rows = [dict(r) for r in con.execute(sql, args)]
    return {"operations": rows, "nb": len(rows)}


def serve(port: int = 8790):
    srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    print(f"Tableau de bord : http://127.0.0.1:{port}  (base : {fin.DB_PATH})")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
