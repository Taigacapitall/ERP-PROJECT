# ADR-028 — Addendum E7c : édition, plage, copier-coller

- **Statut** : proposé (à valider par Josh)
- **Date** : 19/12/2026
- **Complète** : ADR-028 et son addendum E7b. Décisions de départ : `DECISIONS_ARRETEES.md` §4 (E7c-1 à E7c-11).

## Décision

1. **Le composant n'appelle jamais l'API.** Il valide la FORME (règles d'E7a) et remet des `RowChange[]` à l'écran par `onCommit(changes, signal)` ; l'écran fait ses appels (un PATCH par ressource) et répond ligne par ligne (`ok`, `stale`/412, `rejected`/422 avec message déjà traduit, `network`). Le serveur décide (R4).
2. **Écriture pessimiste** : la grille n'affiche la nouvelle valeur que lorsque l'écran renvoie les lignes. Pendant l'envoi, la cellule est marquée « en cours » et non rééditable ; un seul envoi à la fois ; Échap annule par `AbortSignal`. Une ligne sans réponse est « résultat inconnu », jamais un succès.
3. **Perte de focus = valider** si la valeur a changé ET que la forme est valide ; sinon l'éditeur reste ouvert avec l'erreur (`aria-invalid`, `aria-describedby`). Entrée valide et descend, Tab valide et va à droite (Maj inverse), Échap annule. Un conflit 412 garde la saisie : aucun écrasement silencieux, aucun renvoi automatique.
4. **Collage tout ou rien sur la FORME**, puis résultat serveur affiché ligne par ligne ; un collage partiellement appliqué n'est jamais présenté comme réussi. Confirmation au-delà de 20 cellules À MODIFIER, seuil en paramètre (`confirmPasteAbove`). Les cellules déjà égales ne sont pas renvoyées. Une cellule collée sur une plage = une seule cellule (ancre : coin haut-gauche).
5. **Presse-papiers par événements DOM** `copy` / `paste` (pas `navigator.clipboard`) ; lecture de `text/plain` SEULEMENT, tout `text/html` est ignoré. La copie reprend le format d'E7a (séparateur décimal en paramètre, formules neutralisées).
6. **Effacer** (Suppr, Retour arrière, cellule vide collée) : refusé (`not_clearable`) tant que la colonne n'est pas `clearable`. Hors ligne : `editingDisabled` désactive édition, collage et effacement ; aucune file d'attente (J2).
7. **Plage de cellules** : l'ancre est la cellule active ; Maj+flèches, Maj+clic, clic-glisser, Ctrl+A ; `aria-selected` sur les cellules. Ctrl+A sur une cellule de données choisit la plage, sur l'en-tête ou la case il coche les lignes (E7b). La plage n'existe que tant que la cellule active est dans la plage.
8. **Modularité** : logique pure sans DOM (`edit/value.ts`, `range.ts`, `paste.ts`, `commit.ts`, `clipboard.ts`) ; état dans un seul crochet (`use-edit-grid.ts`) ; `DataTable.tsx` ne fait que le brancher. Le noyau d'E7a n'est pas modifié ; les codes propres à E7c (`not_clearable`, `paste_out_of_range`) vivent dans `edit/types.ts`.

## Écarts assumés avec la maquette 03 (annexe B)

- La liste de factures **n'est pas éditable** : l'API n'a aucun PATCH de facture et le client d'une facture est une relation. Le premier usage réel est la **liste des clients** (`PATCH /customers/{id}`, `If-Match` obligatoire, un champ `null` signifie « inchangé »). La maquette illustre la capacité du composant, pas une opération existante.
- Effacer un champ client n'est pas possible côté API : d'où `clearable` faux par défaut.

## Options écartées

- Écriture optimiste avec retour arrière : diverge dès qu'un ETag est périmé ou qu'une règle refuse.
- `navigator.clipboard` : contexte sécurisé et permission de lecture, comportements différents selon les navigateurs.
- Remplissage d'une plage par une cellule collée (Excel) : plus risqué en comptabilité.
- `contenteditable` et `<input type="date">` : l'éditeur reste un `input` texte relu par la saisie d'E7a (mêmes formats que la copie et le collage).

## Conséquences et limites

- Un collage sur N lignes = N appels indépendants, sans transaction : le serveur peut réussir en partie ; l'écran affiche le détail et le composant ne dit jamais « réussi » dans ce cas.
- L'écran doit mettre `rows` à jour AVANT de résoudre la promesse de `onCommit`, sinon l'ancienne valeur réapparaît un instant.
- La frappe directe ne peut pas commencer par `?` (réservé à l'aide, E7b) : F2 d'abord.
- Perte de focus de la fenêtre (Alt+Tab) = perte de focus de l'éditeur : elle valide.
- **Non prouvé** : Ctrl+C / Ctrl+V dans Firefox, Edge, Safari, collage depuis Excel, vue web du bureau (P8). Contrôle partiel Chromium sans interface, hors livraison, voir RAPPORT_E7C (A-19).

## Vérification

`web/tests/data-table/edit/` (114 tests) ; `verify_e7c.sh`.
