---
name: categoriser
description: À invoquer quand l'utilisateur veut classer ses opérations bancaires dans Mes finances — « classe mes dépenses », « catégorise », « il reste des opérations à classer », « refais toute la catégorisation », « mes catégories ne me conviennent pas », « crée des règles pour mes commerçants », ou après un import. Classe les opérations en attente, crée des règles réutilisables, et sait reprendre tout le classement de zéro avec de nouvelles catégories.
---

# Catégoriser les opérations (Mes finances)

Outil : `python fin.py <commande>` depuis la racine du projet (`py fin.py` sous Windows).
Données : base SQLite dans `Documents/Mes finances/` (ou `$FIN_DATA`). Ne jamais écrire dans la base à la main :
toujours passer par `fin.py`, qui sait sauvegarder et propager les classements.

## Comment l'outil classe (à connaître avant d'agir)

Ordre appliqué à chaque opération importée :
1. **Règles manuelles** (`fin.py regles`) : regex sur le libellé normalisé (minuscules, sans accents).
2. **Mémoire des commerçants** : la catégorie majoritaire déjà donnée à ce commerçant.
3. **Règles de base** (`REGLES_BASE` dans `fin.py`) : grandes enseignes (supermarchés, transports, abonnements…).
4. Sinon → catégorie « À classer », avec une suggestion quand c'est possible.

`correspondances.md` (à côté de la base, régénéré par `python fin.py correspondances`) résume ce que l'outil a appris ;
sa section **Indications** contient les réponses de l'utilisateur et prime sur tout le reste. Lisez-la avant de classer.

## A. Classer les opérations en attente (cas courant)

1. `python fin.py a-classer` → lignes `id  date  compte  montant  libellé  → suggestion`.
2. `python fin.py categories` → noms exacts des catégories (à recopier à l'identique, accents compris).
3. Lire `correspondances.md` (section Indications d'abord).
4. Décider, par lots :
   - suggestions justes → `python fin.py valider-suggestions 12,13,14`
   - sinon → `python fin.py classer 15,16 "Restaurants & fast-food" --regle auto`
     (`--regle auto` mémorise le commerçant ; préférez une regex d'**enseigne** quand le libellé contient une ville
     ou un suffixe variable : `--regle "\bboulangerie paul\b"`. Jamais de règle sur un nom de ville seul.)
   - les opérations similaires du même commerçant sont reclassées par ricochet (sauf `--sans-similaires`).
5. Commerçant vraiment opaque : ne pas deviner. Regroupez ces cas en **une seule** question à l'utilisateur, ou
   signalez-les dans l'interface : `python fin.py demander 21,22 "Qu'est-ce que « SAS XYZ 75 » ?"`
   (la ligne apparaît surlignée dans l'onglet À classer ; sa réponse y est mémorisée).
6. Terminer quand `python fin.py a-classer` affiche 0, puis donner un court bilan (combien classées, règles créées).

Repères : boulangerie, crêperie, fast-food, livraison de repas = « Restaurants & fast-food » ; supermarché, épicerie =
« Courses alimentaires » ; train, métro, essence, péage, parking = « Transport & déplacements » ; streaming, jeux, applis =
« Abonnements numériques & jeux » ; loyer, électricité, eau, assurance habitation = « Logement & charges ».
Les virements entre les propres comptes de l'utilisateur vont dans « Virement interne » (exclus des calculs) :
proposez une règle à son nom, par ex. `--regle "\bprenom nom\b"`.

## B. Refaire toute la catégorisation (nouvelles catégories ou classement à reprendre)

Seulement à la demande explicite de l'utilisateur, et après lui avoir montré le plan.

1. **Sauvegarder** : `python fin.py sauvegarde` (copie horodatée dans `sauvegardes/`).
2. **Concevoir les catégories avec lui** : partir de `python fin.py categories` et de ses dépenses réelles
   (`python fin.py habitudes`, `python fin.py resume`). Viser 12 à 20 catégories de dépenses, quelques catégories de revenus.
   Créer les nouvelles : `python fin.py categorie-ajouter "Nom" Dépense|Revenu [BUDGET]`.
3. **Reclasser** : lister les commerçants par fréquence (`python fin.py habitudes`, puis les opérations via l'onglet
   Opérations ou `a-classer`), et reclasser par lots avec `python fin.py classer IDS "Catégorie" --regle "<enseigne>"`.
   Les règles manuelles l'emportent sur la mémoire : une règle par enseigne suffit à reclasser tout l'historique
   de ce commerçant et les imports futurs.
4. Les catégories devenues vides peuvent rester (budget 0) : ne pas supprimer de données.
5. Vérifier : `python fin.py a-classer` = 0, `python fin.py resume` cohérent ; régénérer les rapports :
   `python fin.py rapport`.

## Règles de conduite

- Données personnelles : ne jamais envoyer de libellés, montants ou noms vers un service web. Une recherche web sur un
  nom de commerçant n'est permise qu'en dernier recours, sans aucune autre information.
- Ne pas modifier les budgets sans accord (`python fin.py budget "Catégorie" 50`).
- Ton factuel et bref ; finir en rappelant le tableau de bord : http://127.0.0.1:8790
