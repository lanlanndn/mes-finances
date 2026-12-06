---
name: ajouter-banque
description: À invoquer quand l'utilisateur veut importer dans Mes finances l'export d'une banque qui n'est pas encore reconnue (CSV, OFX, QIF, Excel d'une autre banque) — « ma banque n'est pas le CIC », « l'import refuse mon fichier », « ajoute ma banque », « importe ce CSV ». Ajoute un lecteur pour ce format dans fin.py, le teste, sans casser le format CIC.
---

# Ajouter le format d'export d'une banque

But : que `python fin.py import FICHIER` (et l'onglet Import) comprenne l'export de la banque de l'utilisateur.

## 1. Obtenir un échantillon (sans données sensibles)

- Demander le fichier exporté (CSV ou OFX de préférence ; un relevé PDF ne convient pas).
- Travailler sur un **échantillon anonymisé** : 20 à 30 lignes avec l'en-tête ; remplacer nom, adresse, IBAN, numéros de
  compte et de carte. Si l'utilisateur fournit le fichier complet, créer soi-même l'échantillon anonymisé, et ne jamais
  le committer (`*.csv`, `*.ofx`… sont dans `.gitignore`).
- Repérer : encodage (UTF-8, Windows-1252, Latin-1 ?), séparateur (`;` ou `,`), format de date, virgule décimale,
  montant unique signé ou colonnes Débit/Crédit, lignes d'en-tête ou de pied à ignorer, présence de soldes.

## 2. Écrire le lecteur

Dans `fin.py`, `parser_export(path)` renvoie un dict ; le nouveau format doit produire **exactement** la même structure :

```python
{
  "telechargement": datetime.date | None,   # date de l'export si connue
  "operations": [{"date": date, "compte": "Compte courant", "libelle": norm_libelle(txt),
                  "flux": crédit - débit (float, négatif = dépense), "periode_carte": None}],
  "soldes": [(date, "Compte courant", solde_float)],   # si l'export les donne, sinon []
  "encours": [],                # encours carte non débité (spécifique CIC) : [] ailleurs
  "periodes_carte": set(),
}
```

- Écrire une fonction dédiée (`parser_csv_<banque>`, `parser_ofx`…) et la faire appeler par `parser_export` selon
  l'extension ou une signature du contenu (en-têtes caractéristiques), **avant** la logique CIC (.xlsx) qui reste intacte.
- Python standard uniquement (`csv`, `xml.etree`, `re`…) : aucune dépendance à installer.
- Réutiliser les utilitaires : `montant_fr`, `date_fr`, `norm_libelle`.
- Comptes : « Compte courant », « Carte » (si la banque distingue les opérations carte à débit différé), ou le nom
  du livret (« Livret A »…). Un compte inconnu apparaît automatiquement dans le patrimoine dès qu'un solde est relevé.
- OFX : les montants `TRNAMT` sont déjà signés ; date `DTPOSTED` = AAAAMMJJ ; solde dans `LEDGERBAL`.

## 3. Tester

```
python fin.py import echantillon.csv --simuler
```
Contrôler : nombre d'opérations lues, période, signes (dépenses négatives dans `flux`), soldes. Puis vérifier
que l'ancien format n'a pas régressé si un export CIC de test est disponible. Les doublons sont détectés par
(date, compte, libellé, montant) : réimporter le même fichier doit donner 0 nouvelle opération.

## 4. Finir

- Ajouter le format à la liste du tutoriel (`static/index.html`, section `#tuto-import`) et au README.
- Proposer `/categoriser` pour classer les opérations importées.
- Si l'utilisateur veut partager le lecteur avec d'autres, proposer une pull request sur le dépôt du projet
  (avec l'échantillon anonymisé seulement s'il le valide).
