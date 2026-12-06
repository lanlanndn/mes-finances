# Mes finances

A **100% local** personal finance dashboard: import your bank's export once a month, transactions are categorised
automatically, and you follow budgets, habits, challenges and monthly reports in your browser. Built for students and
tight budgets, usable by anyone.

- **No data leaves your computer**: SQLite database in `Documents/Mes finances/`, server on `127.0.0.1`.
- **No dependencies**: standard Python 3.10+, nothing else to install.
- **Windows, macOS and Linux.**
- Light and dark theme (button at the bottom of the page).
- **The interface is in French** (it was built for a French bank, the CIC). Category names are editable in the
  Settings tab (« Réglages »).

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/captures/tableau-sombre.webp">
    <img src="docs/captures/tableau-clair.webp" alt="Dashboard: balance of the month, cost of living, available money, runway, income and spending per month, available money over time" width="100%">
  </picture>
  <br>
  <sub><b>Dashboard</b> · figures for the last full month and six-month trends (light or dark, following your GitHub theme)</sub>
</p>

<table>
  <tr>
    <td width="50%" valign="top">
      <img src="docs/captures/budgets.webp" alt="Budgets tab: cost-of-living gauge and one gauge per category with the last six months" width="100%">
      <p align="center"><sub><b>Budgets</b> · one gauge per category, ✓/✗ over the last six months</sub></p>
    </td>
    <td width="50%" valign="top">
      <img src="docs/captures/import.webp" alt="Import tab: step-by-step guide and how to have a coding agent add another bank" width="100%">
      <p align="center"><sub><b>Import</b> · the guide shown on first launch, with a ready-to-copy request for a coding agent</sub></p>
    </td>
  </tr>
</table>

<p align="center"><sub>Screenshots made with entirely fictitious data.</sub></p>

## Installation

1. Install **Python 3.10 or later**:
   - Windows: https://www.python.org/downloads/ (tick “Add python.exe to PATH” during installation);
   - macOS: `brew install python` or the python.org installer;
   - Linux: already present on most distributions (`python3 --version`).
2. Download the project: **Code → Download ZIP** on GitHub (then unzip), or
   `git clone https://github.com/lanlanndn/mes-finances.git`.
3. Start the dashboard:
   - **Windows**: double-click `Mes finances.bat`;
   - **macOS / Linux**: run `python3 lancer.py` in the project folder.

   Your browser opens http://127.0.0.1:8790. Close the terminal window to stop it.

On first launch, the **Import** page opens with a step-by-step guide.

## Monthly routine (≈ 5 minutes)

1. Export your transactions from your bank's website (see below).
2. **Import** tab: drop the file → preview → confirm. Transactions already known are skipped, and a backup is made
   before every import.
3. **À classer** tab (“to categorise”): pick a category for new merchants. Every choice is remembered.
4. Read the **Dashboard** and the **Report** for the past month.

## Supported banks

| Bank | Export to use |
|---|---|
| CIC | « Toutes mes opérations », Excel format (.xlsx): accounts, card details, savings accounts, balances and pending card total |
| CIC | « Cartes encours » (.xlsx, any time in the month): detail of card payments not yet debited. They replace the estimate and stay counted as “card to be debited” until the debit date |

**Your bank isn't listed?** Have a coding agent (Claude Code, Cursor, GitHub Copilot…) add its format:

1. Export your transactions as **CSV** or **OFX** (a PDF statement won't work).
2. Make an **anonymised sample**: ~20 rows with the header; replace your name, IBAN and account numbers.
3. Open the project folder in the agent and ask it to add this format to `parser_export` in `fin.py`.
   In **Claude Code**, the bundled skill does it: type `/ajouter-banque`.
4. Check with `python fin.py import sample.csv --simuler`, then import normally.

The exact request to copy is in the Import tab's guide. A parser that works for you will help others too: pull
requests are welcome.

## Categorisation

Order applied at import: **manual rules** → **memory of merchants** already categorised → **base rules** (big chains:
supermarkets, transport, streaming…) → « À classer » with a suggestion.
A new database starts with about twenty common categories, editable in **Réglages** (Settings).

With **Claude Code** open in the project folder, `/categoriser` categorises pending transactions, creates reusable
rules, asks you a single question for ambiguous cases, and can **redo the whole categorisation** with new categories
(after a backup). The skills live in `.claude/skills/`.

Tip: to keep transfers between your own accounts out of the figures, put one in « Virement interne » (internal
transfer) with a rule on your name: `python fin.py classer ID "Virement interne" --regle "\bfirstname lastname\b"`.

## What the dashboard offers

- **Tableau de bord** (dashboard): balance of the month, cost of living vs budget, available money, net worth over
  time, runway at the current pace, budget per category, biggest expenses, recurring expenses.
- **Budgets**: one gauge per category with the expected pace to date and the last 6 months.
- **Habitudes** (habits): recurring merchants (≥ 3 months out of 6 or ≥ 6 visits), monthly and yearly cost, tracking of
  habits you want to cut and the money saved.
- **Défis** (challenges): up to 5 monthly challenges (a euro limit or a number of times), suggested from your overspending.
- **Rapports** (reports): one report per full month, printable to PDF.
- **Simulateur** (simulator): one slider per category, projection of available money up to a target date, “apply as
  budgets”. Handles an optional tuition instalment (Settings; 0 = none) and deducts the instalments of recorded loans.
- **Prêts** (loans): your current loans (student, car, consumer, mortgage…) with their schedule: remaining debt, next
  instalment, instalments left, interest cost, debt curve and full schedule.

### Current loans

Two ways to add a loan in the **Prêts** tab:

- **Form**: amount, rate, disbursement date, total duration and optional deferral (total: interest is added to the
  principal; partial: only interest is paid). A constant-instalment schedule is computed; it may differ by a few
  cents from the bank's.
- **CSV import** of the exact schedule (the bank's amortisation table copied into a spreadsheet):

  ```
  date;evenement;montant;capital;interets;capitalise;capital_restant
  15/09/2024;deblocage;10000,00;;;;10000,00
  15/10/2024;differe;;;8,33;1;10000,00
  15/12/2024;echeance;437,75;429,40;8,35;0;9587,26
  ```

  `evenement`: `deblocage` (funds paid out), `differe` (instalment during a deferral), `echeance` (regular
  instalment). `capitalise` = 1 when interest is added to the principal instead of being paid. Only `date` and
  `montant` are required; comma or dot decimals, `;` `,` or tab separator. Template: button in the tab or
  `python fin.py pret-modele`.

![Loans tab](docs/captures/prets.webp)

Once a loan is recorded:

- **net worth** uses the real debt (remaining principal + accrued interest) instead of the amount received;
- the **simulator** and the **runway** deduct every upcoming instalment, and an alert warns you when the first
  instalment is less than 12 months away;
- if you enter the **label shown on the statement** (loan number, “loan instalment”…), the instalments taken are
  categorised « Remboursement de prêt » (loan repayment) and don't count as spending: only their **interest** counts,
  as « Intérêts d'emprunt » (computed from the schedule). Disbursement lines are never affected.

| Figure | Calculation |
|---|---|
| Balance of the month | income − spending |
| Cost of living | spending excluding tuition, compared with the sum of budgets |
| Available | accounts + savings + cash − card to be debited |
| Net worth | available − debt of recorded loans (otherwise: student loan received) |
| Runway | available money drawn down month by month by the average deficit and upcoming loan instalments |
| Savings since the plan | Σ (reference cost of living − cost of living of the month), if a reference is set |

## Logging expenses from your phone (optional)

A small web app (`/m/`) lets you note an expense right when you pay, from your phone. It installs on the home screen,
**works offline** (entries wait on the phone) and sends them to the computer as soon as it can be reached. Expenses
show up immediately in the dashboard and budgets; when you import the next statement, those it contains are
**replaced automatically** by the bank's line (same amount, close date): no duplicates.

<table>
  <tr>
    <td width="50%" valign="top">
      <img src="docs/captures/telephone-saisie.webp" alt="Phone app, light theme: expense / reimbursement switch, amount, payment method, categories, label, date and Add button" width="100%">
      <p align="center"><sub><b>Entry</b> · amount, payment method, category, done</sub></p>
    </td>
    <td width="50%" valign="top">
      <img src="docs/captures/telephone-mois.webp" alt="Phone app, dark theme: spending of the month against budget per category, then the latest entries with their status" width="100%">
      <p align="center"><sub><b>This month</b> · budget gauges and latest entries (dark theme)</sub></p>
    </td>
  </tr>
</table>

- **Card / transfer**: pending until the statement arrives, then replaced. Card purchases already covered by the
  estimated pending card total are deducted from it.
- **Cash**: final (cash never shows up on a statement).
- **Reimbursements received** (« On m'a remboursé » button): a friend paying back their share, a health-insurance
  refund… They are stored as income (the « Remboursements » category comes first) and replaced the same way by the
  bank's line; money received is never mistaken for an expense of the same amount.
- A sun / moon button switches between light and dark theme (same remembered choice as the dashboard).
- An entry never found in the statement (wrong amount, wrong date) raises an alert on the dashboard; delete it from
  the app or the Opérations tab.

The phone reaches the computer through **[Tailscale](https://tailscale.com)** (an encrypted private network between
your devices, free for personal use). The server still listens only on `127.0.0.1`: Tailscale only relays requests
from your own devices, and only the `/m/` app and its API (protected by a token) answer them.

1. Install Tailscale on the computer and on the phone, signed in to the same account.
2. On the computer, publish the dashboard on your Tailscale network:
   `tailscale serve --bg 8790` (on Linux: `sudo tailscale up --operator=$USER` first). Accept enabling HTTPS
   certificates if asked.
3. **Import** tab → **Téléphone** card: the app's address is shown (`https://<pc>.<tailnet>.ts.net/m/`).
   Click « Associer un téléphone » (pair a phone): a 6-digit code (plus a QR code if `qrencode` is installed) is
   valid for 10 minutes, once.
4. On the phone, open the address, **add it to the home screen**, open the installed app and type the code.
   On iPhone, add it to the home screen *before* pairing: the installed app doesn't share Safari's data.

If the phone can't find the `….ts.net` address (common on iPhone), add a global DNS server in the Tailscale console
(DNS → Nameservers) and enable “Override DNS servers”. This setting also applies to the computer: to keep its own DNS
(filtering, your router's DNS…), run `tailscale set --accept-dns=false` on it.

## Command line

`python fin.py <command>` (`py fin.py` on Windows):

```
serve [--port 8790]                      start the server without opening the browser
import FILE [--simuler]                  import an export (preview only with --simuler)
a-classer                                pending transactions (id, suggestion)
classer ID[,ID…] "Category" [--regle auto|REGEX]
valider-suggestions ID[,ID…]
categories | budget "Category" 50 | categorie-ajouter "Name" Dépense 20
solde "Compte courant" 812.40 [YYYY-MM-DD]
resume [YYYY-MM] | rapport [YYYY-MM] | habitudes
param [KEY VALUE] | regles | correspondances | sauvegarde
prets                                    current loans (debt, next instalment)
pret-import FILE.csv "Name" [--preteur X] [--motif LABEL] [--taux 1.2]
pret-calcul "Name" AMOUNT RATE YYYY-MM-DD DURATION [--differe N] [--partiel] [--motif LABEL]
pret-motif ID LABEL | pret-supprimer ID | pret-modele
```

## Data and privacy

Everything is stored in `Documents/Mes finances/` (change it with the `FIN_DATA` environment variable):
`finances.db` (the database), `sauvegardes/` (last 30 backups, one before each import), `imports/` (imported
statements), `correspondances.md` (readable categorisation memory). The server only listens on your machine (phone
entries go through Tailscale, see above). Bank files (`*.xlsx`, `*.csv`, `*.ofx`, `*.db`…) are excluded from git:
never publish them.

## License

MIT, see [LICENSE](LICENSE).
