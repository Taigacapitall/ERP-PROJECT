# ADR-028 — Addendum E7b : la grille du tableau

- **Statut** : proposé (à valider par Josh)
- **Date** : 17/12/2026
- **Complète** : ADR-028 (découpage d'E7 en quatre sous-briques)

## Décision

1. **Grille = affichage du noyau.** Elle ne lit que le tableau des colonnes affichées, calculé en amont (E7d masque et fige sans toucher à la navigation). `DataTable` ne calcule rien : tri, filtre, totaux et requête serveur viennent de `core/` (E7a), inchangé. Un type de colonne étendu (`GridColumn`) ajoute `cell` et `filterable` sans modifier le noyau.
2. **Virtualisation** : `@tanstack/react-virtual` 3.14.32 seule (version exacte, du 03/12/2026, plus récente admissible au 18/12/2026), hauteurs de ligne fixes ; pas de `@tanstack/react-table`, pour ne pas avoir deux sources de vérité avec le noyau.
3. **Mode serveur honnête** : la grille n'applique jamais tri ni filtre localement et ne présente jamais les totaux d'un chargement partiel comme le total des données (mention « lignes chargées »). Colonnes triables et filtrables = champs déclarés par le serveur, opérateurs limités à ceux que D3 exprime.
4. **Pagination D3 sans total** : le pied affiche « N lignes chargées » et un bouton « Charger plus » ; le chargement automatique ne demande qu'une fois par curseur. **Écart assumé avec la maquette 03**, qui montre « 1 – 9 sur 1 284 » et des pastilles de pages : D3 n'offre ni total ni saut de page.
5. **Accessibilité** : rôle `grid`, `aria-rowindex` absolus, une seule cellule dans l'ordre de tabulation, ligne active toujours montée, focus rendu à l'origine à la fermeture d'une boîte. Aucun état porté par la couleur seule.
6. **Chaînes** : toutes dans le groupe `dataTable` de `fr.ts` et `en.ts` ; clés finissant par `heading` (jamais `title`, réservé aux titres d'écran par `TitleKey`).

## Options écartées

- `react-table` : doublon avec le noyau.
- Tri et filtre locaux sur des données partielles en mode serveur : faux ordre, faux totaux.
- Compteur de pages : impossible sans total (D3).

## Conséquences et limites

- La géométrie dynamique de la virtualisation est posée par référence DOM, car `tests/design.test.ts` interdit l'attribut `style` : à valider (RAPPORT_E7B, A-05).
- Un seul filtre par colonne depuis le panneau ; pas de plage sur une colonne en mode serveur.
- Le comportement en navigateur réel (mise en page, fluidité, lecteurs d'écran) n'est pas prouvé : à faire avec E4.

## Vérification

`web/tests/data-table/grid/` (78 tests) ; `verify_e7b.sh`.
