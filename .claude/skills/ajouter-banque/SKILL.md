---
name: ajouter-banque
description: Use when the user wants to import into Mes finances the export of a bank that isn't recognised yet (CSV, OFX, QIF, another bank's Excel file) — "my bank isn't CIC", "the import rejects my file", "add my bank", "import this CSV", « ma banque n'est pas le CIC », « l'import refuse mon fichier », « ajoute ma banque ». Adds a parser for that format to fin.py and tests it, without breaking the CIC format.
---

# Add a bank's export format

Goal: make `python fin.py import FILE` (and the Import tab) understand the user's bank export.

## 1. Get a sample (without sensitive data)

- Ask for the exported file (CSV or OFX preferably; a PDF statement won't work).
- Work on an **anonymised sample**: 20 to 30 rows with the header; replace name, address, IBAN, account and card
  numbers. If the user provides the full file, make the anonymised sample yourself, and never commit it (`*.csv`,
  `*.ofx`… are in `.gitignore`).
- Identify: encoding (UTF-8, Windows-1252, Latin-1?), separator (`;` or `,`), date format, decimal comma, single
  signed amount or Debit/Credit columns, header or footer lines to skip, whether balances are included.

## 2. Write the parser

In `fin.py`, `parser_export(path)` returns a dict; the new format must produce **exactly** the same structure:

```python
{
  "telechargement": datetime.date | None,   # export date, if known
  "operations": [{"date": date, "compte": "Compte courant", "libelle": norm_libelle(txt),
                  "flux": credit - debit (float, negative = expense), "periode_carte": None}],
  "soldes": [(date, "Compte courant", balance_float)],   # if the export has them, otherwise []
  "encours": [],                # pending deferred-debit card total (CIC-specific): [] elsewhere
  "periodes_carte": set(),
  "encours_detaille": [],       # detailed card amounts not yet debited (CIC « Cartes encours »): [] elsewhere
}
```

- Write a dedicated function (`parser_csv_<bank>`, `parser_ofx`…) and have `parser_export` call it based on the file
  extension or a content signature (characteristic headers), **before** the CIC (.xlsx) logic, which stays untouched.
- Standard Python only (`csv`, `xml.etree`, `re`…): no dependency to install.
- Reuse the helpers: `montant_fr`, `date_fr`, `norm_libelle`.
- Accounts: « Compte courant » (current account), « Carte » (if the bank separates deferred-debit card transactions),
  or the savings account's name (« Livret A »…). An unknown account appears in net worth automatically as soon as a
  balance is recorded.
- OFX: `TRNAMT` amounts are already signed; `DTPOSTED` date = YYYYMMDD; balance in `LEDGERBAL`.

## 3. Test

```
python fin.py import sample.csv --simuler
```
Check: number of transactions read, period, signs (expenses negative in `flux`), balances. Then make sure the old
format hasn't regressed if a test CIC export is available. Duplicates are detected by (date, account, label, amount):
importing the same file again must give 0 new transactions.

## 4. Finish

- Add the format to the tutorial list (`static/index.html`, section `#tuto-import`) and to the README.
- Suggest `/categoriser` to categorise the imported transactions.
- If the user wants to share the parser, suggest a pull request on the project's repository (with the anonymised
  sample only if they approve).
