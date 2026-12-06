# Mes finances

Un tableau de bord de finances personnelles **100 % local** : vous importez l'export de votre banque une fois par mois,
les opérations sont classées automatiquement, et vous suivez budgets, habitudes, défis et rapports mensuels dans votre
navigateur. Pensé pour les étudiants et les petits budgets, utilisable par tous.

- **Aucune donnée ne quitte votre ordinateur** : base SQLite dans `Documents/Mes finances/`, serveur sur `127.0.0.1`.
- **Aucune dépendance** : Python 3.10+ standard, rien à installer d'autre.
- **Windows, macOS et Linux.**
- Thème clair et sombre (bouton en bas de page).

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/captures/tableau-sombre.webp">
    <img src="docs/captures/tableau-clair.webp" alt="Tableau de bord : solde du mois, train de vie, argent disponible, autonomie, revenus et train de vie par mois, évolution de l'argent disponible" width="100%">
  </picture>
  <br>
  <sub><b>Tableau de bord</b> · indicateurs du mois écoulé et tendances sur six mois (thème clair ou sombre selon celui de GitHub)</sub>
</p>

<table>
  <tr>
    <td width="50%" valign="top">
      <img src="docs/captures/budgets.webp" alt="Onglet Budgets : jauge du train de vie et jauges par catégorie avec l'historique des six derniers mois" width="100%">
      <p align="center"><sub><b>Budgets</b> · une jauge par poste, ✓/✗ sur les six derniers mois</sub></p>
    </td>
    <td width="50%" valign="top">
      <img src="docs/captures/import.webp" alt="Onglet Import : guide pas à pas et marche à suivre pour faire ajouter une autre banque par un agent de codage" width="100%">
      <p align="center"><sub><b>Import</b> · le guide affiché au premier lancement, avec la demande à copier pour un agent de codage</sub></p>
    </td>
  </tr>
</table>

<p align="center"><sub>Captures réalisées avec des données entièrement fictives.</sub></p>

## Installation

1. Installez **Python 3.10 ou plus récent** :
   - Windows : https://www.python.org/downloads/ (cochez « Add python.exe to PATH » pendant l'installation) ;
   - macOS : `brew install python` ou l'installeur de python.org ;
   - Linux : déjà présent sur la plupart des distributions (`python3 --version`).
2. Téléchargez le projet : bouton **Code → Download ZIP** sur GitHub (puis décompressez), ou
   `git clone https://github.com/lanlanndn/mes-finances.git`.
3. Lancez le tableau de bord :
   - **Windows** : double-cliquez sur `Mes finances.bat` ;
   - **macOS / Linux** : `python3 lancer.py` dans le dossier du projet.

   Le navigateur s'ouvre sur http://127.0.0.1:8790. Fermez la fenêtre du terminal pour arrêter.

Au premier lancement, la page **Import** s'ouvre avec un guide pas à pas.

## Utilisation mensuelle (≈ 5 minutes)

1. Exportez vos opérations depuis le site de votre banque (voir ci-dessous).
2. Onglet **Import** : déposez le fichier → aperçu → confirmer. Les opérations déjà connues sont ignorées et une
   sauvegarde est faite avant chaque import.
3. Onglet **À classer** : choisissez la catégorie des nouveaux commerçants. Chaque choix est mémorisé.
4. Lisez le **Tableau de bord** et le **Rapport** du mois écoulé.

## Banques prises en charge

| Banque | Export à utiliser |
|---|---|
| CIC | « Toutes mes opérations », format Excel (.xlsx) : comptes, détail carte, livrets, soldes et encours carte |

**Votre banque n'y est pas ?** Faites ajouter son format par un agent de codage (Claude Code, Cursor, GitHub Copilot…) :

1. Exportez vos opérations en **CSV** ou **OFX** (un relevé PDF ne convient pas).
2. Faites un **échantillon anonymisé** : ~20 lignes avec l'en-tête ; remplacez nom, IBAN et numéros de compte.
3. Ouvrez le dossier du projet dans l'agent et demandez-lui d'ajouter ce format à `parser_export` dans `fin.py`.
   Dans **Claude Code**, le skill fourni s'en charge : tapez `/ajouter-banque`.
4. Vérifiez avec `python fin.py import echantillon.csv --simuler`, puis importez normalement.

Le texte exact de la demande à copier est dans le guide de l'onglet Import. Un lecteur qui fonctionne pour vous servira
aussi aux autres : les pull requests sont bienvenues.

## Classement des opérations

Ordre appliqué à l'import : **règles manuelles** → **mémoire des commerçants** déjà classés → **règles de base**
(grandes enseignes : supermarchés, transports, streaming…) → « À classer » avec une suggestion.
Une base neuve démarre avec une vingtaine de catégories courantes, modifiables dans **Réglages**.

Avec **Claude Code** ouvert dans le dossier du projet, `/categoriser` classe les opérations en attente, crée des règles
réutilisables, vous pose une seule question pour les cas ambigus, et peut **refaire toute la catégorisation** avec de
nouvelles catégories (après une sauvegarde). Les skills sont dans `.claude/skills/`.

Astuce : pour que les virements entre vos propres comptes soient exclus des calculs, classez-en un dans
« Virement interne » avec une règle à votre nom : `python fin.py classer ID "Virement interne" --regle "\bprenom nom\b"`.

## Ce que propose le tableau de bord

- **Tableau de bord** : solde du mois, train de vie vs budget, argent disponible, évolution du patrimoine, autonomie au
  rythme actuel, budget par catégorie, plus grosses dépenses, dépenses récurrentes.
- **Budgets** : jauges par poste avec le rythme attendu à date et l'historique des 6 derniers mois.
- **Habitudes** : commerçants récurrents (≥ 3 mois sur 6 ou ≥ 6 passages), coût mensuel et annuel, suivi des
  habitudes « à couper » et de l'économie réalisée.
- **Défis** : jusqu'à 5 défis mensuels (limite en euros ou en nombre de fois), suggérés à partir de vos dérapages.
- **Rapports** : un rapport par mois complet, imprimable en PDF.
- **Simulateur** : un curseur par catégorie, projection de l'argent disponible jusqu'à une date cible, « Appliquer comme
  budgets ». Gère une mensualité de scolarité éventuelle (Réglages ; 0 = aucune) et déduit les mensualités des
  prêts enregistrés.
- **Prêts** : vos prêts en cours (étudiant, auto, conso, immobilier…) avec leur échéancier : dette restante,
  prochaine échéance, mensualités restantes, coût des intérêts, courbe de la dette et échéancier complet.

### Prêts en cours

Deux façons d'ajouter un prêt dans l'onglet **Prêts** :

- **Formulaire** : montant, taux, date de déblocage, durée totale et différé éventuel (total : les intérêts
  s'ajoutent au capital ; partiel : seuls les intérêts sont payés). L'échéancier à mensualités constantes est
  calculé ; il peut différer de quelques centimes de celui de la banque.
- **Import CSV** de l'échéancier exact (tableau d'amortissement de la banque recopié dans un tableur) :

  ```
  date;evenement;montant;capital;interets;capitalise;capital_restant
  15/09/2024;deblocage;10000,00;;;;10000,00
  15/10/2024;differe;;;8,33;1;10000,00
  15/12/2024;echeance;437,75;429,40;8,35;0;9587,26
  ```

  `evenement` : `deblocage` (fonds versés), `differe` (échéance pendant un différé), `echeance` (mensualité).
  `capitalise` = 1 quand les intérêts sont ajoutés au capital au lieu d'être payés. Seules `date` et `montant`
  sont obligatoires ; virgule ou point décimal, séparateur `;` `,` ou tabulation. Modèle : bouton de l'onglet
  ou `python fin.py pret-modele`.

![Onglet Prêts](docs/captures/prets.webp)

Une fois un prêt enregistré :

- le **patrimoine net** utilise la dette réelle (capital restant dû + intérêts courus) au lieu du prêt reçu ;
- le **simulateur** et l'**autonomie** déduisent chaque mensualité à venir, et une alerte prévient quand la
  première mensualité arrive dans les 12 mois ;
- si vous indiquez le **libellé sur le relevé** (n° du prêt, « échéance prêt »…), les mensualités prélevées sont
  classées « Remboursement de prêt » et ne comptent pas comme une dépense : seuls leurs **intérêts** comptent, en
  « Intérêts d'emprunt » (calculés depuis l'échéancier). Les lignes de déblocage ne sont jamais concernées.

| Indicateur | Calcul |
|---|---|
| Solde du mois | revenus − dépenses |
| Train de vie | dépenses hors scolarité, comparées au total des budgets |
| Disponible | comptes + livrets + espèces − carte à débiter |
| Patrimoine net | disponible − dette des prêts enregistrés (à défaut : prêt étudiant reçu) |
| Autonomie | disponible épuisé mois par mois par le déficit moyen et les mensualités de prêt à venir |
| Économies depuis le plan | Σ (train de vie de référence − train de vie du mois), si une référence est définie |

## Saisie depuis le téléphone (facultatif)

Une petite appli web (`/m/`) permet de noter une dépense au moment de l'achat, depuis le téléphone. Elle
s'installe sur l'écran d'accueil, **fonctionne sans réseau** (les saisies attendent dans le téléphone) et les envoie
au PC dès qu'il est joignable. Les dépenses apparaissent tout de suite dans le tableau de bord et les budgets ; à
l'import du relevé suivant, celles qui y figurent sont **remplacées automatiquement** par la ligne de la banque
(même montant, date proche) : aucun doublon.

- **Carte / virement** : en attente du relevé, puis remplacées. Les achats carte déjà couverts par l'« encours carte »
  estimé en sont déduits.
- **Espèces** : définitives (elles n'apparaissent jamais dans un relevé).
- **Remboursements reçus** (bouton « On m'a remboursé ») : un ami qui vous rend sa part, un remboursement de
  mutuelle… Ils sont rangés en revenu (catégorie « Remboursements » proposée d'abord) et remplacés de la même façon
  par la ligne de la banque ; un crédit n'est jamais confondu avec une dépense du même montant.
- Un bouton soleil / lune bascule entre thème clair et sombre (même choix mémorisé que le tableau de bord).
- Une saisie jamais retrouvée dans le relevé (mauvais montant, mauvaise date) déclenche une alerte au tableau de
  bord ; elle se supprime depuis l'appli ou l'onglet Opérations.

Le téléphone joint le PC par **[Tailscale](https://tailscale.com)** (réseau privé chiffré entre vos appareils, gratuit
pour un usage personnel). Le serveur continue de n'écouter que sur `127.0.0.1` : Tailscale lui relaie seulement les
requêtes de vos appareils, et seules l'appli `/m/` et son API (protégée par un jeton) y répondent.

1. Installez Tailscale sur le PC et sur le téléphone, connectés au même compte.
2. Sur le PC, publiez le tableau de bord dans votre réseau Tailscale :
   `tailscale serve --bg 8790` (sous Linux : `sudo tailscale up --operator=$USER` d'abord). Acceptez l'activation
   des certificats HTTPS si elle est proposée.
3. Onglet **Import** → carte **Téléphone** : l'adresse de l'appli s'affiche (`https://<pc>.<tailnet>.ts.net/m/`).
   Cliquez sur « Associer un téléphone » : un code à 6 chiffres (et un QR code si `qrencode` est installé) est
   valable 10 minutes, une seule fois.
4. Sur le téléphone, ouvrez l'adresse, **ajoutez-la à l'écran d'accueil**, ouvrez l'appli installée et tapez le code.
   Sur iPhone, faites l'ajout à l'écran d'accueil *avant* d'associer : l'appli installée ne partage pas les données
   de Safari.

Si le téléphone ne trouve pas l'adresse `….ts.net` (fréquent sur iPhone), ajoutez un serveur DNS global dans la
console Tailscale (DNS → Nameservers) et activez « Override DNS servers ». Ce réglage s'applique aussi au PC :
pour qu'il garde son propre DNS (filtrage, DNS de la box…), lancez-y `tailscale set --accept-dns=false`.

## Ligne de commande

`python fin.py <commande>` (`py fin.py` sous Windows) :

```
serve [--port 8790]                      lance le serveur sans ouvrir le navigateur
import FICHIER [--simuler]               importe un export (aperçu seul avec --simuler)
a-classer                                opérations en attente (id, suggestion)
classer ID[,ID…] "Catégorie" [--regle auto|REGEX]
valider-suggestions ID[,ID…]
categories | budget "Catégorie" 50 | categorie-ajouter "Nom" Dépense 20
solde "Compte courant" 812.40 [AAAA-MM-JJ]
resume [AAAA-MM] | rapport [AAAA-MM] | habitudes
param [CLE VALEUR] | regles | correspondances | sauvegarde
prets                                    prêts en cours (dette, prochaine échéance)
pret-import FICHIER.csv "Nom" [--preteur X] [--motif LIBELLÉ] [--taux 1.2]
pret-calcul "Nom" MONTANT TAUX AAAA-MM-JJ DUREE [--differe N] [--partiel] [--motif LIBELLÉ]
pret-motif ID LIBELLÉ | pret-supprimer ID | pret-modele
```

## Données et confidentialité

Tout est stocké dans `Documents/Mes finances/` (modifiable avec la variable d'environnement `FIN_DATA`) :
`finances.db` (la base), `sauvegardes/` (30 dernières copies, une avant chaque import), `imports/` (relevés importés),
`correspondances.md` (mémoire de classement lisible). Le serveur n'écoute que sur votre machine (la saisie mobile passe par Tailscale, voir plus haut). Les fichiers bancaires
(`*.xlsx`, `*.csv`, `*.ofx`, `*.db`…) sont exclus de git : ne les publiez jamais.

## Licence

MIT, voir [LICENSE](LICENSE).
